"""The "Record while you drive" part of the Studio tab. The recording itself runs in a program of its own (livecapture.py); this only
changes the settings, starts and stops it, and shows what it says it is doing."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from . import livecapture as LC
from . import livecapture_setup as RS
from . import recordings, studio
from .config import RecordingSettings, Settings
from .overlay_window import CORNERS

CARD, TEXT, DIM = "#131824", "#f3f6fa", "#8794a6"
GOOD, BAD, WARN = "#34e089", "#ff5d6c", "#ffc83d"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
AUTO = {"off": "Off", "race": "Every race", "session": "Every session"}


# ---- pure helpers (tested) -------------------------------------------------------------------------------------------

def clock(seconds: float) -> str:
    s = int(seconds or 0)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def status_line(st: dict, ready: bool) -> tuple:
    """What the recorder is doing, as (text, colour)."""
    state = st.get("state", "off")
    notes = "  ".join(f"Note: {n}." if not n.endswith(".") else f"Note: {n}" for n in st.get("notes") or [])
    done = f"  Last: {os.path.basename(st['file'])} ({clock(st.get('seconds', 0))}, {st.get('why', '')})." if st.get("file") else ""
    if state == "recording":
        lost = st.get("lost") or {}
        text = (f"● Recording  {clock(st.get('seconds', 0))}   {st.get('bytes', 0) / LC.GB:.1f} GB   {st.get('free_gb', 0):.0f} GB free   "
                f"{lost.get('lost', 0)} of {lost.get('frames', 0)} frames lost")
        return "   ".join(x for x in (text, st.get("message"), notes) if x), WARN if lost.get("warn") else BAD
    if state in ("preparing", "stopping"):
        return st.get("message") or state, WARN
    if state == "waiting":
        return "   ".join(x for x in (st.get("message", "") + done, notes) if x), GOOD
    if state == "error":
        return st.get("message") or "Recording failed.", BAD
    if not ready:
        return "Press Set up recording once (not during a race). It copies the OBS on this PC for KerbApex; your own OBS is not touched.", DIM
    return "   ".join(x for x in (st.get("message", ""), done.strip(), notes) if x) or "Ready. Nothing is being recorded.", DIM


def youtube_button(state: Optional[dict]) -> str:
    """What the button says: the connected channel, or what it does."""
    name = (state or {}).get("channel") or ""
    return f"YouTube: {name[:24]}" if name else "Connect YouTube"


def move_now_note(move_to: str) -> str:
    """What the panel says when Move videos now is pressed, if the move cannot start. "" = it can."""
    if not move_to.strip():
        return "Choose a folder under 'When finished, move to' first."
    return ""


def changed(settings: dict, new: dict) -> dict:
    """All settings with these recording ones laid in; ValueError when one of them cannot be."""
    rec = RecordingSettings.model_validate({**(settings.get("recording") or {}), **new})
    return {**settings, "recording": rec.model_dump()}


# ---- the controls ----------------------------------------------------------------------------------------------------

class RecordBox(ttk.Frame):
    def __init__(self, parent, panel) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.panel = panel
        cfg = Settings.load().recording
        self.status: dict = {}
        self.setting_up = False
        head = ttk.Frame(self, style="Card.TFrame")
        head.pack(fill="x")
        tk.Label(head, text="Record while you drive", bg=CARD, fg=TEXT, font=("Segoe UI", 12, "bold")).pack(side="left")
        self.b_stop = ttk.Button(head, text="Stop", command=LC.request_stop, style="Stop.TButton", state="disabled")
        self.b_stop.pack(side="right")
        self.b_start = ttk.Button(head, text="Start recording", command=self.start, style="Go.TButton")
        self.b_start.pack(side="right", padx=8)
        self.b_setup = ttk.Button(head, text="Set up recording", command=self.setup)
        self.b_setup.pack(side="right")
        row = ttk.Frame(self, style="Card.TFrame")
        row.pack(fill="x", pady=(8, 0))
        self.v = {"auto": tk.StringVar(value=AUTO[cfg.auto] if cfg.auto in AUTO else AUTO["off"]), "overlay": tk.BooleanVar(value=cfg.overlay),
                  "mic": tk.BooleanVar(value=cfg.mic), "mic_device": tk.StringVar(value=cfg.mic_device),
                  "camera": tk.BooleanVar(value=cfg.camera), "camera_device": tk.StringVar(value=cfg.camera_device),
                  "camera_corner": tk.StringVar(value=cfg.camera_corner), "camera_size": tk.StringVar(value=str(round(cfg.camera_size * 100))),
                  "camera_dx": tk.StringVar(value=str(cfg.camera_dx)), "camera_dy": tk.StringVar(value=str(cfg.camera_dy)),
                  "move_to": tk.StringVar(value=cfg.move_to)}

        def label(where, text: str) -> None:
            ttk.Label(where, text=text, style="Dim.TLabel").pack(side="left", padx=(0, 6))

        def field(where, key: str, width: int, choices=None) -> None:
            w = (ttk.Combobox(where, textvariable=self.v[key], values=choices, state="readonly", width=width) if choices else
                 ttk.Entry(where, textvariable=self.v[key], width=width))
            w.pack(side="left", padx=(0, 14))
            for event in ("<<ComboboxSelected>>",) if choices else ("<Return>", "<FocusOut>"):
                w.bind(event, lambda e: self.save())
        label(row, "By itself")
        field(row, "auto", 13, list(AUTO.values()))
        ttk.Checkbutton(row, text="Overlay", variable=self.v["overlay"], command=self.save).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(row, text="Microphone", variable=self.v["mic"], command=self.save).pack(side="left", padx=(0, 6))
        field(row, "mic_device", 14)
        ttk.Button(row, text="Folder…", command=self.choose_folder).pack(side="right")
        ttk.Button(row, text="Show recordings", command=self.show_folder).pack(side="right", padx=8)
        cam = ttk.Frame(self, style="Card.TFrame")
        cam.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(cam, text="Camera", variable=self.v["camera"], command=self.save).pack(side="left", padx=(0, 6))
        field(cam, "camera_device", 14)
        field(cam, "camera_corner", 12, list(CORNERS))
        label(cam, "width %")
        field(cam, "camera_size", 5)
        label(cam, "from the side")
        field(cam, "camera_dx", 5)
        label(cam, "top/bottom")
        field(cam, "camera_dy", 5)
        hint = ttk.Frame(self, style="Card.TFrame")
        hint.pack(fill="x", pady=(6, 0))
        ttk.Label(hint, text="Beside Microphone and Camera: a part of the device's name, or blank for the usual one.", style="Dim.TLabel").pack(side="left")
        self.youtube: Optional[dict] = None            # what is known of the connection; None = not asked yet
        self.b_youtube = ttk.Button(hint, text=youtube_button(None), command=self.connect)
        self.b_youtube.pack(side="right")
        after = ttk.Frame(self, style="Card.TFrame")
        after.pack(fill="x", pady=(6, 0))
        label(after, "When finished, move to")
        field(after, "move_to", 40)
        ttk.Button(after, text="Choose…", command=self.choose_move).pack(side="left")
        ttk.Button(after, text="Move videos now", command=self.move_now).pack(side="right", padx=8)
        self.b_upload = ttk.Button(after, text="Upload to YouTube…", command=self.upload)
        self.b_upload.pack(side="right")
        self.line = tk.Label(self, bg=CARD, fg=DIM, anchor="w", justify="left", wraplength=1000, font=("Segoe UI", 9))
        self.line.pack(fill="x", pady=(6, 0))
        self.said: Optional[str] = None                # a message of the panel itself, until the recorder says something new
        if not RS.installed_obs():
            self.b_setup.state(["disabled"])
            self.said = "Recording needs OBS Studio on this PC (obsproject.com)."
        elif cfg.auto != "off" and RS.is_ready() and LC.read_status()["state"] in ("off", "error"):
            LC.spawn("watch")
        self.after(300, self.refresh)
        self.after(1500, self.ask_youtube)

    def busy(self) -> bool:
        return LC.read_status()["state"] not in ("off", "error")

    def config_now(self) -> RecordingSettings:
        return Settings.load().recording

    # -- settings
    def form(self) -> dict:
        g = {k: v.get() for k, v in self.v.items()}
        return {**g, "auto": next(k for k, t in AUTO.items() if t == g["auto"]), "camera_size": float(g["camera_size"]) / 100,
                "camera_dx": int(g["camera_dx"]), "camera_dy": int(g["camera_dy"])}

    def save(self, **more) -> bool:
        try:
            now = {"recording": self.config_now().model_dump(), **self.panel.current_settings()}
            new = changed(now, {**self.form(), **more})
        except (ValueError, StopIteration):
            self.said = "One of the camera numbers is not valid: width 5 to 60 %, distances 0 or more."
            return False
        self.said = None
        kept = self.panel.api.safe("PUT", "/api/settings", new)
        if (kept or {}).get("recording") != new["recording"]:               # StintRadio is not running (or is an older one): write the file
            Settings.model_validate(new).save()
        if new["recording"]["auto"] != "off" and RS.is_ready() and not self.busy():
            LC.spawn("watch")
        return True

    def choose_folder(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), initialdir=LC.folder(self.config_now()), title="Where recordings go (this window shows folders only, no videos)")
        if not d:
            return
        if self.save(folder=str(Path(d))) and any(p.lower().startswith(("dropbox", "onedrive")) for p in Path(d).parts):
            self.said = "That folder is synced: every recording would be uploaded while you race. Another folder is better."

    def choose_move(self) -> None:
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), initialdir=self.v["move_to"].get() or None, title="Where finished recordings are moved to (this window shows folders only, no videos)")
        if d:
            self.v["move_to"].set(str(Path(d)))
            self.save()

    def move_now(self) -> None:
        """Move the finished recordings to the folder above now, instead of after the next one."""
        if not self.save():
            return
        note = move_now_note(self.v["move_to"].get())
        if note:
            self.said = note
            return
        LC.move_soon()
        self.said = "Moving the finished videos. Each is checked before its original is removed."

    # -- YouTube
    def _tool(self, *args: str) -> Optional[dict]:
        """Run one of the recorder's commands that answers with JSON."""
        try:
            r = subprocess.run(LC.command(*args), capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL,
                               cwd=str(Path(__file__).resolve().parent.parent), creationflags=NO_WINDOW)
            return json.loads(r.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def ask_youtube(self) -> None:
        if not studio.available():
            self.b_youtube.state(["disabled"])
            return

        def go() -> None:
            st = self._tool("youtube")
            self.master.later(lambda: self._youtube(st))
        threading.Thread(target=go, daemon=True).start()

    def _youtube(self, st: Optional[dict]) -> None:
        self.youtube = st
        self.b_youtube.config(text=youtube_button(st))

    def connect(self) -> None:
        """Sign in on Google's page in the browser. Which account it is and what it may do is decided there."""
        tab, st = self.master, self.youtube
        if (self.panel.api.safe("GET", "/api/state") or {}).get("status") == "driving":
            self.said = "Connect YouTube when you have finished driving: it opens a browser window."
            return
        if tab.proc and tab.proc.poll() is None:
            self.said = "Studio is busy; connect YouTube when it has finished."
            return
        if st is None:
            self.said = "The YouTube connection is being looked up; try again in a moment."
            self.ask_youtube()
            return
        if st["channel"] and not messagebox.askyesno("KerbApex Studio", f"Connected to the channel {st['channel']}.\n\nSign in again, with this or another account?",
                                                     parent=self.winfo_toplevel()):
            return
        client = ""
        if not st["client"]:
            if not messagebox.askokcancel("KerbApex Studio", "YouTube needs a file from your own Google Cloud project, once: client_secret_….json. How to get it is in "
                                          "DriverDirector's README under YouTube.\n\nPress OK to choose that file.", parent=self.winfo_toplevel()):
                return
            client = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="The client_secret file from Google", initialdir=str(Path.home() / "Downloads"),
                                                filetypes=[("Google client file", "*.json")])
            if not client:
                return
        tab.log("Connecting YouTube…", clear=True)
        tab.state.set("Sign in to Google in the browser window that opens.")

        def done(code: int) -> None:
            tab.state.set("YouTube is connected." if code == 0 else "YouTube was not connected; the lines above say why.")
            self.ask_youtube()
        tab._run(LC.command("connect", *([client] if client else [])), after=done)

    def upload(self) -> None:
        """Pick a recording, see its title and text, and send it as a private draft. It runs like the video maker's upload, in the tab's log."""
        tab = self.master
        if not studio.available():
            self.said = "Uploading runs from the source download of KerbApex only."
            return
        if self.busy() and LC.read_status()["state"] == "recording":
            self.said = "Upload when the recording has finished: it would take your connection while you race."
            return
        if tab.proc and tab.proc.poll() is None:
            self.said = "Studio is busy; upload when it has finished."
            return
        if self.youtube is not None and not self.youtube["channel"]:
            self.said = "YouTube is not connected: press Connect YouTube first."
            return
        last = recordings.newest(self.config_now())
        video = filedialog.askopenfilename(parent=self.winfo_toplevel(), title="Which recording?", filetypes=[("Recordings", "*.mp4"), ("All files", "*.*")],
                                           initialdir=str(last.parent) if last else LC.folder(self.config_now()), initialfile=last.name if last else "")
        if not video:
            return
        self.said = "Reading the race's details…"
        self.b_upload.state(["disabled"])

        def go() -> None:
            d = self._tool("draft", video)
            tab.later(lambda: self._upload(video, d))
        threading.Thread(target=go, daemon=True).start()

    def _upload(self, video: str, d: Optional[dict]) -> None:
        self.b_upload.state(["!disabled"])
        self.said = None
        if d is None:
            self.said = "The recording's details could not be read, so nothing was uploaded."
            return
        gb = os.path.getsize(video) / LC.GB if os.path.exists(video) else 0
        if not messagebox.askyesno("KerbApex Studio", f"Upload this recording to your YouTube channel as a PRIVATE draft?\nYou make it public yourself, on YouTube.\n\n"
                                   f"{os.path.basename(video)}  ({gb:.1f} GB)\n\nTitle: {d['title']}\n\n{d['description'][:600]}", parent=self.winfo_toplevel()):
            return
        tab = self.master
        tab.log("Uploading as a private draft…", clear=True)
        tab._run(LC.command("upload", video), after=tab.upload_ended, keep=studio.upload_log(video))

    def show_folder(self) -> None:
        cfg = self.config_now()
        last = recordings.newest(cfg)
        d = last.parent if last else Path(LC.folder(cfg))
        if last and sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(last)], creationflags=NO_WINDOW)
        elif d.is_dir() and sys.platform == "win32":
            os.startfile(str(d))
        else:
            self.said = "There are no recordings yet."

    # -- start, stop, set up
    def start(self) -> None:
        if not self.save():
            return
        self.said = "Starting…"
        LC.request_start()

    def setup(self) -> None:
        self.setting_up, self.said = True, "Setting up recording…"

        def go() -> None:
            try:
                p = subprocess.Popen(LC.command("setup"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                                     cwd=str(Path(__file__).resolve().parent.parent), creationflags=NO_WINDOW)
                for line in p.stdout:
                    if line.strip():
                        self.said = line.strip()
                p.wait()
            except OSError as e:
                self.said = f"Setting up failed: {e}"
            self.setting_up = False
        threading.Thread(target=go, daemon=True).start()

    def refresh(self) -> None:
        st, ready = LC.read_status(), RS.is_ready()
        if st.get("at") != self.status.get("at") and not self.setting_up and self.status:
            self.said = None
        self.status = st
        text, colour = status_line(st, ready)
        moving = recordings.read_move()
        if moving and st["state"] in ("off", "waiting"):
            text = f"{text}   {moving}"
        self.line.config(text=self.said or text, fg=WARN if self.said else colour)
        state = st["state"]
        self.b_start.state(["!disabled"] if ready and not self.setting_up and state in ("off", "error", "waiting") else ["disabled"])
        self.b_stop.state(["!disabled"] if state == "recording" else ["disabled"])
        self.b_setup.state(["!disabled"] if not self.setting_up and state in ("off", "error") and self.has_obs() else ["disabled"])
        self.b_setup.config(text="Set up again" if ready else "Set up recording")
        self.after(1000, self.refresh)

    def has_obs(self) -> bool:
        if not hasattr(self, "_obs"):
            self._obs = RS.installed_obs() is not None
        return self._obs
