"""Record while you drive: the game, the KerbApex overlay, your camera and the sound, with a hidden OBS of KerbApex's own.

    python -m stintradio record setup           copy the installed OBS for KerbApex and try it once (not while you drive)
    python -m stintradio record start           record now, until "stop", the game closes or the drive is nearly full
    python -m stintradio record watch           wait for a race and record it, one after the other (recording.auto)
    python -m stintradio record stop            stop the recording (and the waiting)
    python -m stintradio record status
    python -m stintradio record tracks show|hide FILE       let an editor see the separate sound tracks, or only the full mix again

It is a program of its own: whatever goes wrong here, the game, the engineer and the control panel carry on. The panel reads what it
does from livecapture/status.json and stops it by writing livecapture/stop. The picture is taken from the game itself (OBS "game capture"), so
no other window can get into it; the graphics card's video encoder does the work, and OBS runs below normal priority.
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from . import livecapture_setup as RS
from . import mp4tracks, voicewindow
from .config import RecordingSettings, Settings
from .overlay_window import GAMES, MAX_H, MAX_W, clean_geom, rect_for

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
BELOW_NORMAL = 0x00004000 if sys.platform == "win32" else 0
DETACHED = 0x00000008 if sys.platform == "win32" else 0
GB = 2 ** 30
RACE = 2                                             # session_info's type
MUTEX = "KerbApexRecorder"
TITLES = {"RRRE64.exe": "RaceRoom Racing Experience", "Le Mans Ultimate.exe": "Le Mans Ultimate"}
LEFT_S = 6.0                                         # this long in the main menu is the end of a race
LOST_TOTAL, LOST_NOW = 0.005, 0.02                   # frames lost that are worth a warning: over the whole recording, over the last half minute


class Problem(Exception):
    """Something the user can read and act on."""


# ---- pure helpers (tested) -------------------------------------------------------------------------------------------

def folder(cfg: RecordingSettings) -> str:
    return cfg.folder or str(Path(os.environ.get("USERPROFILE") or Path.home()) / "Videos" / "KerbApex")


def writable(where: str) -> bool:
    """A file can be made there now. OBS puts up a dialog when it cannot, so it is tried first; it also wakes a sleeping drive."""
    try:
        Path(where).mkdir(parents=True, exist_ok=True)
        f = Path(where) / ".kerbapex_test"
        f.write_bytes(b"x")
        f.unlink()
        return True
    except OSError:
        return False


def gb_needed(cfg: RecordingSettings, w: int, h: int) -> float:
    """Free space a recording must find: room for `minutes` of it, and what always stays free. The size is the picture's."""
    return RS.bitrate(cfg, w, h) * 1e6 / 8 * cfg.minutes * 60 / GB + cfg.keep_free_gb


LEAST_MBPS = 40                                       # a full drive may lower the picture quality to this, not further


def fitted(cfg: RecordingSettings, w: int, h: int, free_gb: float) -> int:
    """The bitrate for a picture of this size. Chosen by itself, it is lowered in steps of 10 so that `minutes` fit on the drive."""
    best = RS.bitrate(cfg, w, h)
    if cfg.bitrate_mbps:
        return best
    room = (free_gb - cfg.keep_free_gb) * GB * 8 / (cfg.minutes * 60) / 1e6
    return best if room >= best else max(min(LEAST_MBPS, best), int(room // 10) * 10)


def obs_window(title: str, cls: str, exe: str) -> str:
    """A window the way OBS writes it down: title:class:program, with : and # escaped."""
    return ":".join(p.replace("#", "#22").replace(":", "#3A") for p in (title, cls, exe))


def overlay_place(geom: Optional[dict], outer: tuple, client: tuple) -> Optional[tuple]:
    """(x, y, w, h) of the overlay in the picture. On screen it is placed by the game's window with its frame; the picture is without."""
    g = clean_geom(geom)
    if g is None:
        return None
    x, y, w, h = rect_for(g, outer)
    return x - client[0], y - client[1], w, h


def camera_box(cfg: RecordingSettings, w: int, h: int, scale: float = 1.0) -> dict:
    """OBS's placement of the camera: a 16:9 box in a corner, the picture cropped to fill it. `scale`: how much larger the picture is than the window."""
    bw = w * cfg.camera_size
    bh = bw * 9 / 16
    dx, dy = cfg.camera_dx * scale, cfg.camera_dy * scale
    left, top = "left" in cfg.camera_corner, "top" in cfg.camera_corner
    return {"positionX": float(dx if left else w - dx - bw), "positionY": float(dy if top else h - dy - bh),
            "alignment": 5, "boundsType": "OBS_BOUNDS_SCALE_OUTER", "boundsAlignment": 0, "boundsWidth": float(bw), "boundsHeight": float(bh),
            "cropToBounds": True}


def tracks(*on: int) -> dict:
    return {str(i): i in on for i in range(1, 7)}


def sound_plan(engineer: bool) -> dict:
    """Which sound goes on which track: 1 everything, 2 game, 3 microphone, 4 engineer. Without the engineer's own window (an older
    StintRadio, or none) track 1 takes all of the PC's sound, so nothing you heard is missing."""
    if engineer:
        return {"Game sound": tracks(1, 2), "Engineer": tracks(1, 4), "Microphone": tracks(1, 3)}
    return {"Game sound": tracks(2), "PC sound": tracks(1), "Microphone": tracks(1, 3)}


def pick(items: list, want: str) -> Optional[dict]:
    """The device whose name contains `want` (case ignored); with nothing asked, the first real one."""
    real = [i for i in items if i.get("itemValue") and i.get("itemEnabled", True)]
    if not want:
        return real[0] if real else None
    return next((i for i in real if want.lower() in str(i.get("itemName", "")).lower()), None)


class Lost:
    """Frames that did not make it, from OBS's counters: in all since the start, and over the last half minute."""

    def __init__(self) -> None:
        self.first: Optional[tuple] = None
        self.seen: list = []

    def add(self, t: float, drawn: int, missed: int, encoded: int, skipped: int) -> dict:
        now = (drawn, missed, encoded, skipped)
        if self.first is None:
            self.first = now
        self.seen = [s for s in self.seen if t - s[0] <= 30.0] + [(t, now)]
        whole, late = self._share(self.first, now), self._share(self.seen[0][1], now)
        return {"frames": now[0] - self.first[0], "lost": (now[1] - self.first[1]) + (now[3] - self.first[3]), "share": round(whole, 5),
                "recent": round(late, 5), "warn": now[0] - self.first[0] > 600 and (whole > LOST_TOTAL or late > LOST_NOW)}

    @staticmethod
    def _share(a: tuple, b: tuple) -> float:
        return max((b[1] - a[1]) / max(1, b[0] - a[0]), (b[3] - a[3]) / max(1, b[2] - a[2]))


class RaceWatch:
    """When a recording starts and ends by itself. It ends when you are back in the main menu, not at the flag, so what you say after a
    race is still in it."""

    def __init__(self, auto: str) -> None:
        self.auto, self.gone_since = auto, None

    def wants(self, kind: Optional[int]) -> bool:
        return kind == RACE if self.auto == "race" else kind is not None and kind >= 0

    def start(self, seen: dict) -> bool:
        self.gone_since = None
        return bool(seen.get("driving")) and self.wants(seen.get("type"))

    def over(self, seen: dict, now: float) -> bool:
        if self.wants(seen.get("type")):
            self.gone_since = None
            return False
        if self.gone_since is None:
            self.gone_since = now
        return now - self.gone_since >= LEFT_S


# ---- what is going on in the game ------------------------------------------------------------------------------------

class Game:
    """The running game: its window, whether you are in the car, and the session. It reads the game's own memory, so it works without
    the engineer."""

    def __init__(self) -> None:
        self.sim, self.exe = None, ""
        self._win = None

    def running(self) -> str:
        from .sims.registry import programs
        up = programs()
        return next((exe for exe in GAMES.values() if exe.lower() in up), "")

    def look(self) -> dict:
        """{"exe", "driving", "type"}: type 0 practice, 1 qualifying, 2 race, 3 warm-up, None when there is no session."""
        exe = self.running()
        if exe != self.exe:
            self._close()
            self.exe = exe
        out = {"exe": exe, "driving": False, "type": None}
        if not exe:
            return out
        try:
            if self.sim is None:
                from .sims.registry import discover
                cfg = Settings.load().live
                self.sim = next(c for c in discover().values() if c.exe == exe).open(cfg)
            out["driving"] = self.sim.sample() is not None
            kind = (self.sim.session_info() or {}).get("type")
            out["type"] = kind if isinstance(kind, int) and kind >= 0 else None
        except Exception:                                        # noqa: BLE001  (starting or closing: nothing to read yet)
            self._close()
        return out

    def _close(self) -> None:
        try:
            if self.sim is not None:
                self.sim.close()
        except Exception:                                        # noqa: BLE001
            pass
        self.sim = None

    def window(self) -> Optional[dict]:
        """The game's window: its rectangle, the picture inside it (screen coordinates), title and class; None when minimised or not there."""
        from ctypes import wintypes
        from .overlay_window import Win
        self._win = self._win or Win()
        hwnd, outer = self._win.game_window([self.exe or self.running()])
        if not hwnd:
            return None
        u, r, p = self._win.u, wintypes.RECT(), wintypes.POINT(0, 0)
        u.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(r))
        u.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(p))
        cls = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(wintypes.HWND(hwnd), cls, 256)
        if r.right < 320 or r.bottom < 200:
            return None
        return {"outer": outer, "client": (p.x, p.y, p.x + r.right, p.y + r.bottom), "title": self._win.title(hwnd), "class": cls.value,
                "exe": self.exe or self.running()}


# ---- the hidden OBS ----------------------------------------------------------------------------------------------------

class Obs:
    """KerbApex's OBS, over its websocket."""

    def __init__(self) -> None:
        self.c = None
        self.proc: Optional[subprocess.Popen] = None
        self.scale = 1.0                                                     # how much larger the picture is than the game's window

    def launch(self, cfg: RecordingSettings, w: int, h: int, where: str) -> None:
        from driverdirector.launcher import clear_obs_crash_flags
        clear_obs_crash_flags(str(RS.obs_dir() / "config"))                # a crash mark would make it wait on a question nobody sees
        password = RS.write_config(cfg, w, h, where)
        exe = RS.exe_path()
        self.proc = subprocess.Popen(RS.start_command(), cwd=str(exe.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, creationflags=NO_WINDOW | BELOW_NORMAL)
        end = time.monotonic() + 60
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise Problem("The recorder's OBS closed as soon as it started.")
            try:
                self.connect(password)
                self.c.get_scene_list()                                     # answers only when the scene collection is loaded
                break
            except Exception:                                               # noqa: BLE001
                self.c = None
                time.sleep(1.0)
        else:
            raise Problem("The recorder's OBS did not answer.")
        self.no_stray_devices()

    def connect(self, password: str) -> None:
        import logging
        import obsws_python as ws
        logging.getLogger("obsws_python").setLevel(logging.CRITICAL)          # it prints every try while OBS is still starting
        self.c = ws.ReqClient(host="127.0.0.1", port=RS.PORT, password=password, timeout=5)

    def no_stray_devices(self) -> None:
        """OBS adds the default microphone by itself in a new set-up. Nothing listens here that was not asked for."""
        for i in list(self.c.get_input_list().inputs):
            self.c.remove_input(i["inputName"])

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    # -- the scene
    def put(self, name: str, kind: str, settings: dict) -> None:
        """This source, with these settings, made if it is not there."""
        if name in [i["inputName"] for i in self.c.get_input_list().inputs]:
            self.c.set_input_settings(name, settings, True)
        else:
            self.c.create_input(RS.SCENE, name, kind, settings, True)

    def filter(self, source: str, name: str, kind: str, settings: dict) -> None:
        if name in [f["filterName"] for f in self.c.get_source_filter_list(source).filters]:
            self.c.set_source_filter_settings(source, name, settings, True)
        else:
            self.c.create_source_filter(source, name, kind, settings)

    def sharp(self, source: str, size: tuple) -> None:
        """Enlarge with OBS's sharpest filter; by itself it would enlarge a softer way. Without need for it (or without it) nothing changes."""
        try:
            if self.scale > 1.001:
                self.filter(source, "Enlarge", "scale_filter", {"resolution": f"{size[0]}x{size[1]}", "sampling": "lanczos"})
            elif "Enlarge" in [f["filterName"] for f in self.c.get_source_filter_list(source).filters]:
                self.c.remove_source_filter(source, "Enlarge")
        except Exception:                                                    # noqa: BLE001  (a softer picture is better than no recording)
            pass

    def place(self, name: str, transform: dict) -> None:
        item = self.c.get_scene_item_id(RS.SCENE, name).scene_item_id
        self.c.set_scene_item_transform(RS.SCENE, item, transform)

    def devices(self, name: str, prop: str) -> list:
        return self.c.get_input_properties_list_property_items(name, prop).property_items

    def build(self, cfg: RecordingSettings, win: dict, base: str, geom: Optional[dict], engineer: bool) -> list:
        """The whole scene, bottom to top. Returns what could not be had (a camera that is not plugged in must not cost you the recording)."""
        notes = []
        want = {"Game", *sound_plan(engineer)} - (set() if cfg.mic else {"Microphone"}) | ({"Camera"} if cfg.camera else set()) | ({"Overlay"} if cfg.overlay else set())
        for i in list(self.c.get_input_list().inputs):
            if i["inputName"] not in want:                                   # switched off since: its device is let go
                self.c.remove_input(i["inputName"])
        l, t, r, b = win["client"]
        w, h = RS.picture(cfg, r - l, b - t)
        self.scale = w / (r - l)
        self.c.set_video_settings(cfg.fps, 1, w, h, w, h)
        target = obs_window(win["title"], win["class"], win["exe"])
        fill = {"positionX": 0.0, "positionY": 0.0, "alignment": 5, "boundsType": "OBS_BOUNDS_SCALE_INNER", "boundsAlignment": 0,
                "boundsWidth": float(w), "boundsHeight": float(h)}
        self.put("Game", "game_capture", {"capture_mode": "window", "window": target, "priority": 2, "capture_cursor": False,
                                          "capture_overlays": False, "limit_framerate": True})
        self.sharp("Game", (w, h))
        self.place("Game", fill)
        if cfg.camera:
            self.put("Camera", "dshow_input", {})                            # without a device it opens nothing yet
            cam = pick(self.devices("Camera", "video_device_id"), cfg.camera_device)
            if cam:
                self.put("Camera", "dshow_input", {"video_device_id": cam["itemValue"], "res_type": 1, "resolution": "1280x720", "frame_interval": 333333})
                self.place("Camera", camera_box(cfg, w, h, self.scale))
            else:
                self.c.remove_input("Camera")
                notes.append("the camera was not found")
        at = overlay_place(geom, win["outer"], win["client"]) if cfg.overlay else None
        if at:
            self.overlay(base, at)
        elif cfg.overlay:
            notes.append("the overlay is not in the picture (StintRadio is not running)")
        plan = sound_plan(engineer)
        self.put("Game sound", "wasapi_process_output_capture", {"window": target, "priority": 2})
        if engineer:
            self.put("Engineer", "wasapi_process_output_capture", {"window": obs_window(voicewindow.TITLE, voicewindow.CLASS, "pythonw.exe"), "priority": 0})
        else:
            self.put("PC sound", "wasapi_output_capture", {"device_id": "default"})
            notes.append("the engineer has no track of his own (StintRadio is off or an older version), so track 1 is the PC's sound as your headphones get it, with Windows' sound effects")
        if cfg.mic:
            self.put("Microphone", "wasapi_input_capture", {"device_id": "default"} if not cfg.mic_device else {"device_id": "none"})
            if cfg.mic_device:
                mic = pick(self.devices("Microphone", "device_id"), cfg.mic_device)
                if mic is None:
                    notes.append(f"no microphone with \"{cfg.mic_device}\" in its name; the default one is used")
                self.put("Microphone", "wasapi_input_capture", {"device_id": mic["itemValue"] if mic else "default"})
            try:
                self.filter("Microphone", "Louder", "gain_filter", {"db": float(cfg.mic_boost_db)})
                self.filter("Microphone", "Peaks", "limiter_filter", {"threshold": -3.0, "release_time": 60})
            except Exception:                                                # noqa: BLE001  (a quiet voice is better than no recording)
                notes.append("your microphone could not be made louder")
        for name, on in plan.items():
            if name != "Microphone" or cfg.mic:
                self.c.set_input_audio_tracks(name, on)
        return notes

    def overlay(self, base: str, at: tuple) -> None:
        x, y, w, h = at
        k = max(1.0, min(self.scale, MAX_W / w, MAX_H / h))                  # drawn anew at the larger size, so its text stays sharp
        x, y, w, h = x * self.scale, y * self.scale, round(w * k), round(h * k)
        self.put("Overlay", "browser_source", {"url": base + "/overlay_native", "width": w, "height": h, "fps_custom": True, "fps": 15,
                                               "reroute_audio": False, "shutdown": False, "restart_when_active": False})
        self.place("Overlay", {"positionX": float(x), "positionY": float(y), "alignment": 5, "boundsType": "OBS_BOUNDS_NONE",
                               "scaleX": self.scale / k, "scaleY": self.scale / k})

    def has_picture(self) -> bool:
        """OBS has hold of the game's picture (it takes a second or two after the scene is built)."""
        item = self.c.get_scene_item_id(RS.SCENE, "Game").scene_item_id
        return self.c.get_scene_item_transform(RS.SCENE, item).scene_item_transform.get("sourceWidth", 0) > 0

    # -- recording
    def start(self, name: str, where: str) -> None:
        self.c.set_record_directory(where)
        self.c.set_profile_parameter("Output", "FilenameFormatting", f"{name}_%CCYY.%MM.%DD-%hh.%mm")
        self.c.start_record()
        end = time.monotonic() + 20
        idle = 0
        while time.monotonic() < end and idle < 8:                           # a start can hang: count it only when bytes arrive
            time.sleep(0.5)
            s = self.c.get_record_status()
            if s.output_active and s.output_bytes > 0:
                return
            idle = 0 if s.output_active else idle + 1                        # it gave up: no use in waiting on
        raise Problem("OBS did not start writing the recording.")

    def stop(self) -> str:
        path = self.c.stop_record().output_path
        end = time.monotonic() + 30
        while time.monotonic() < end and self.c.get_record_status().output_active:       # it still writes the table of contents
            time.sleep(0.25)
        return path

    def progress(self) -> dict:
        r, s = self.c.get_record_status(), self.c.get_stats()
        return {"active": bool(r.output_active), "seconds": r.output_duration / 1000, "bytes": r.output_bytes,
                "counts": (s.render_total_frames, s.render_skipped_frames, s.output_total_frames, s.output_skipped_frames)}

    def close(self) -> None:
        """Ask it to close, as its own window button would; end it (this one only) if it does not."""
        if not self.alive():
            return
        pid = self.proc.pid
        try:
            self.c.disconnect()                                              # or OBS waits for us while closing
        except Exception:                                                    # noqa: BLE001
            pass
        if sys.platform == "win32":
            from .overlay_window import Win
            win = Win()
            for h in win.windows():
                if win.pid(h) == pid and "obs" in win.title(h).lower():
                    win.u.PostMessageW(h, 0x0010, 0, 0)                       # WM_CLOSE
        try:
            self.proc.wait(15)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
        self.c = self.proc = None


# ---- the recorder ------------------------------------------------------------------------------------------------------

def status_file() -> Path:
    return RS.home() / "status.json"


def stop_file() -> Path:
    return RS.home() / "stop"


def now_file() -> Path:
    return RS.home() / "start"                        # "record now", for a recorder that is waiting for a race


def read_status(now: Optional[float] = None) -> dict:
    """What the recorder does; "off" when it has not said anything for a while (it was ended)."""
    try:
        st = json.loads(status_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "off"}
    if st.get("state") not in ("off", "error") and (now or time.time()) - st.get("at", 0) > 90:
        return {**st, "state": "off", "message": "The recorder stopped unexpectedly. What it had recorded is kept."}
    return st


def ask(url: str) -> Optional[dict]:
    try:
        with urllib.request.urlopen(url, timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except (OSError, ValueError):
        return None


def amd_also_records() -> str:
    """AMD Software's own capture runs all the time with some of its options: then the card encodes twice."""
    if sys.platform != "win32":
        return ""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\AMD\DVR") as k:
            on = lambda v: str(winreg.QueryValueEx(k, v)[0]) == "1"
            return "AMD Software's Instant GIF is on, so the card may be encoding twice: turn it off in AMD Software." if on("DvrEnabled") and on("InstantGifEnabled") else ""
    except OSError:
        return ""


class Recorder:
    """One run of the recorder: get ready, record, stop. Every outside thing is passed in, so it can be tested."""

    def __init__(self, cfg: RecordingSettings, port: int = 6420, obs: Optional[Obs] = None, game: Optional[Game] = None,
                 now: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 free: Callable[[str], int] = lambda d: shutil.disk_usage(d).free, fetch: Callable[[str], Optional[dict]] = ask,
                 engineer: Callable[[], bool] = voicewindow.is_open, load: Optional[Callable[[], RecordingSettings]] = None,
                 finished: Callable[[], None] = lambda: None) -> None:
        self.cfg, self.base = cfg, f"http://127.0.0.1:{port}"
        self.load = load or (lambda: self.cfg)
        self.finished = finished                                 # called after every recording
        self.obs, self.game = obs or Obs(), game or Game()
        self.now, self.sleep, self.free, self.fetch, self.engineer = now, sleep, free, fetch, engineer
        self.where = self.to = folder(cfg)
        self.writable = writable
        self.status: dict = {"state": "off"}
        self.win: Optional[dict] = None
        self.geom: Optional[dict] = None
        self.notes: list = []
        self.built: Optional[tuple] = None
        self.last: dict = {}
        self.rate, self.size, self.launched = 0, (1920, 1080), 0          # Mbit/s and size of the picture; the Mbit/s OBS was started with

    def say(self, state: str, message: str = "", **more) -> None:
        self.status = {"state": state, "message": message, "at": time.time(), "pid": os.getpid(), "notes": self.notes, **more}
        try:
            f = status_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.status), encoding="utf-8")
            tmp.replace(f)
        except OSError:
            pass

    def stopped(self) -> bool:
        return stop_file().exists()

    # -- before
    def check(self) -> dict:
        """The game's window, once everything a recording needs is there."""
        if not RS.is_ready():
            raise Problem("Recording is not set up yet: press Set up recording first (not during a race).")
        if self.fetch("http://127.0.0.1:6421/api/health") is not None:
            raise Problem("A replay video is being made; record when that is finished.")
        if not self.game.look()["exe"]:
            raise Problem("No game is running.")
        win = self.game.window()
        if win is None:
            raise Problem("The game's window is minimised: bring it up first.")
        w, h = RS.picture(self.cfg, win["client"][2] - win["client"][0], win["client"][3] - win["client"][1])
        where = next((d for d in dict.fromkeys((self.where, folder(RecordingSettings()))) if self.writable(d)), None)
        if where is None:
            raise Problem(f"The folder for recordings cannot be written to: {self.where}")
        have = self.free(where) / GB
        rate = fitted(self.cfg, w, h, have)
        need = gb_needed(self.cfg.model_copy(update={"bitrate_mbps": rate}), w, h)
        if have < need:
            raise Problem(f"Not enough room: {where} has {have:.0f} GB free and {self.cfg.minutes} minutes need about {need:.0f} GB.")
        self.rate, self.size = rate, (w, h)
        return win

    def room_changed(self) -> bool:
        """The drive has clearly less or more room than when OBS was started, so another picture quality fits."""
        try:
            return abs(fitted(self.cfg, *self.size, self.free(self.where) / GB) - self.rate) >= 20
        except OSError:
            return False

    def scene_key(self, win: dict) -> tuple:
        """What the scene was built for: when this changes it is built again."""
        return win["outer"], win["client"], win["title"], self.engineer(), self.fetch(self.base + "/api/health") is not None

    def ready(self) -> None:
        """OBS up and the scene built, before the race, so the start itself costs nothing."""
        self.win = self.check()
        if self.obs.alive() and abs(self.launched - self.rate) >= 20:
            self.obs.close()                                     # it reads the picture quality only when it starts; a small step is not worth that
        if not self.obs.alive():
            self.say("preparing", "Starting the recorder…")
            self.obs.launch(self.cfg.model_copy(update={"bitrate_mbps": self.rate}), *self.size, self.where)
            self.launched = self.rate
        key = self.scene_key(self.win)
        self.geom = (self.fetch(self.base + "/api/overlay") or {}).get("geom")
        if self.geom is None and key[-1]:                        # never moved: where the overlay puts itself
            from .overlay_window import default_geom
            self.geom = default_geom("top-right", (640, 420), 24)
        self.notes = self.obs.build(self.cfg, self.win, self.base, self.geom, key[3])
        self.built = key
        if self.rate < RS.bitrate(self.cfg, *self.size):
            self.notes.append(f"the drive has little room, so the picture quality is lowered to {self.rate} Mbit/s")
        amd = amd_also_records()
        if amd:
            self.notes.append(amd)

    # -- while recording
    def begin(self) -> None:
        """Start the file. A USB drive can drop out for some seconds: then the recording goes to the Videos folder instead."""
        name, spare = TITLES.get(self.win["exe"], "Game"), folder(RecordingSettings())
        for where in dict.fromkeys((self.where, spare)):
            if not self.writable(where) or self.free(where) / GB < self.cfg.keep_free_gb:
                continue
            try:
                self.obs.start(name, where)
            except Exception:                                    # noqa: BLE001
                if not self.obs.alive():
                    raise
                continue
            if where != self.where:
                self.notes = [*self.notes, f"the drive of {self.where} did not answer, so this recording is in {where}"]
            self.to = where
            return
        raise Problem(f"The recording could not be written to {self.where}, and not to {spare} either.")

    def record(self, over: Callable[[dict], bool]) -> str:
        """Record until told to stop, until `over`, or until it has to. Returns why it ended."""
        until = self.now() + 10
        while not self.obs.has_picture():                        # or the recording begins black
            if self.now() > until:
                self.notes = [*self.notes, "the game's picture was not there yet when recording began"]
                break
            self.sleep(0.25)
        self.begin()
        lost, misses, why, share, gone = Lost(), 0, "", {}, 0
        again = 0
        while not why:
            self.sleep(1.0)
            seen = self.game.look()
            try:
                p = self.obs.progress()
                misses = 0
            except Exception:                                    # noqa: BLE001
                misses += 1
                if not self.obs.alive() or misses >= 10:
                    raise Problem("The recorder's OBS stopped working. What it had recorded is kept.") from None
                continue
            share = lost.add(self.now(), *p["counts"])
            try:
                left = self.free(self.to) / GB
            except OSError:                                      # the drive is gone: OBS will stop by itself
                left = float("inf")
            if not p["active"] and again < 3 and not self.stopped():
                again += 1
                self.begin()                                     # the drive dropped out: carry on in a new file
                self.notes = [*self.notes, "the recording broke off once and goes on in a second file"]
                lost = Lost()
                continue
            gone = gone + 1 if not seen["exe"] else 0
            self.say("recording", "Frames are being lost: lower the picture quality or the frame rate after this race." if share["warn"] else "",
                     seconds=round(p["seconds"]), bytes=p["bytes"], free_gb=round(min(left, 1e6), 1), lost=share)
            self.follow_overlay()
            why = ("stopped" if self.stopped() else "the race is over" if over(seen) else "the game was closed" if gone >= 3 else
                   "the drive is nearly full" if left < self.cfg.keep_free_gb else "" if p["active"] else "OBS stopped recording by itself")
        self.say("stopping", "Finishing the file…")
        try:
            path = self.obs.stop() if p["active"] else ""
        except Exception:                                        # noqa: BLE001
            path = ""
        if path:
            try:
                mp4tracks.show(path, every=False)
            except (OSError, ValueError):
                self.notes = [*self.notes, "the separate sound tracks could not be hidden: a video player may play the wrong one"]
        self.last = {"file": path, "why": why, "lost": share, "seconds": round(p["seconds"])}
        return why

    def follow_overlay(self) -> None:
        """The overlay was moved or resized: the one in the picture follows."""
        if not self.cfg.overlay or self.geom is None:
            return
        g = (self.fetch(self.base + "/api/overlay") or {}).get("geom")
        if g and g != self.geom:
            self.geom = g
            at = overlay_place(g, self.win["outer"], self.win["client"])
            if at:
                try:
                    self.obs.overlay(self.base, at)
                except Exception:                                # noqa: BLE001  (never worth losing the recording for)
                    pass

    # -- the two ways to run
    def once(self) -> int:
        try:
            self.ready()
            self.record(lambda seen: False)
        except Exception as e:                                   # noqa: BLE001
            return self._failed(e)
        self.obs.close()
        self.say("off", f"Recorded: {self.last['why']}.", **self.last)
        self.finished()
        return 0

    def watch(self) -> int:
        """Wait for races. OBS is started while you are still in the menu; never in the middle of a race, unless you press Start."""
        rule, skip = RaceWatch(self.cfg.auto), False
        while not self.stopped():
            try:
                cfg = self.load()                                # changed in the panel: it counts from the next recording
                if cfg.auto == "off":
                    break
                if cfg != self.cfg:
                    self.cfg, self.where = cfg, folder(cfg)
                    self.obs.close()
                rule.auto = cfg.auto
                waiting = "Waiting for a race" if rule.auto == "race" else "Waiting for you to drive"
                seen = self.game.look()
                now = now_file().exists()
                now_file().unlink(missing_ok=True)
                win = self.game.window() if seen["exe"] else None
                if now:
                    self.ready()
                    self.record(lambda s: False)
                    skip = self._after()
                elif not seen["exe"]:
                    self.obs.close()
                    self.say("waiting", waiting + ": no game is running.", **self.last)
                elif skip and rule.wants(seen["type"]):
                    self.say("waiting", "Stopped. Recording starts again with the next race.", **self.last)
                elif not self.obs.alive():
                    skip = False
                    if seen["driving"]:
                        self.say("waiting", "You are already driving: recording starts with the next race, or press Start recording.", **self.last)
                    elif win is None:
                        self.say("waiting", waiting + ": the game is minimised.", **self.last)
                    else:
                        self.ready()
                elif rule.start(seen):
                    if win and win["client"] != self.win["client"]:
                        self.ready()                             # the window has another size or place than when it was prepared
                    self.record(lambda s: rule.over(s, self.now()))
                    skip = self._after()
                else:
                    skip = False
                    if win and not seen["driving"] and (self.scene_key(win) != self.built or self.room_changed()):
                        self.ready()
                    self.say("waiting", waiting + ". Ready.", **self.last)
            except Exception as e:                               # noqa: BLE001
                return self._failed(e, self.last)
            self.sleep(1.0 if self.obs.alive() else 3.0)
        self.obs.close()
        self.say("off", "Automatic recording is off.", **self.last)
        return 0

    def _after(self) -> bool:
        """After a recording: True when you stopped it yourself, so the same race is not started again."""
        stop_file().unlink(missing_ok=True)
        self.finished()
        if self.last["why"] == "the drive is nearly full":
            raise Problem("The drive is nearly full: recording has stopped.")
        return self.last["why"] == "stopped"

    def _failed(self, e: Exception, last: Optional[dict] = None) -> int:
        try:
            self.obs.close()
        except Exception:                                        # noqa: BLE001
            pass
        self.say("error", str(e) if isinstance(e, Problem) else f"Recording failed: {type(e).__name__}: {e}", **(last or {}))
        return 1


# ---- setting it up -----------------------------------------------------------------------------------------------------

def for_recording(s: Settings) -> RecordingSettings:
    """The recording's settings; with no microphone named, the one you talk to the engineer with (Windows' default can change by itself)."""
    r = s.recording
    return r.model_copy(update={"mic_device": s.live.ptt_mic}) if s.live.ptt_mic and not r.mic_device else r


def setup(cfg: RecordingSettings, log: Callable[[str], None] = print, game: Optional[Game] = None) -> None:
    """Copy the installed OBS, start the copy once and see that it answers, has the encoder and listens to nothing."""
    if (game or Game()).look()["driving"]:
        raise Problem("You are driving. Set up recording when you are out of the car.")
    source = RS.installed_obs()
    if source is None:
        raise Problem("OBS Studio is not installed. Install it from obsproject.com, then try again.")
    if RS.is_current(source):
        log("The recorder's OBS is up to date.")
    else:
        size = sum(f.stat().st_size for f in source.rglob("*") if f.is_file())
        RS.home().mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(RS.home()).free < size + 5 * GB:
            raise Problem(f"Setting up needs {size / GB:.1f} GB free on the drive of {RS.home()}.")
        log(f"Copying OBS ({size / 2 ** 20:.0f} MB)...")
        RS.copy_obs(source)
    log("Starting it once. If Windows asks about network access, choose Cancel: it only talks to this PC.")
    obs = Obs()
    try:
        obs.launch(cfg, 1920, 1080, folder(cfg))
        kinds = obs.c.get_input_kind_list(True).input_kinds
        missing = [k for k in ("game_capture", "browser_source", "wasapi_process_output_capture") if k not in kinds]
        if missing:
            raise Problem("This OBS cannot do what recording needs: " + ", ".join(missing))
        if obs.c.get_input_list().inputs:
            raise Problem("The recorder's OBS opened a sound device by itself; recording stays off.")
    finally:
        obs.close()
    log("Recording is ready.")


# ---- the command line --------------------------------------------------------------------------------------------------

def command(*args: str) -> list:
    """The command line that runs the recorder without a window."""
    from .gui import sibling, windowless
    if getattr(sys, "frozen", False):
        return [sibling(sys.executable), "record", *args]
    return [windowless(sys.executable), "-m", "stintradio", "record", *args]


def spawn(*args: str) -> None:
    """Start the recorder on its own, so closing the panel does not end a recording."""
    stop_file().unlink(missing_ok=True)
    subprocess.Popen(command(*args), cwd=str(Path(__file__).resolve().parent.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=DETACHED | NO_WINDOW | BELOW_NORMAL)


def move_soon() -> None:
    """Recordings go to their other drive in a program of its own, so a race that starts meanwhile is not kept waiting."""
    if Settings.load().recording.move_to:
        subprocess.Popen(command("move"), cwd=str(Path(__file__).resolve().parent.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=DETACHED | NO_WINDOW | BELOW_NORMAL)


def request_start() -> None:
    """Record now: through the recorder that is waiting, or with a new one."""
    if read_status().get("state") in ("waiting", "preparing"):
        now_file().write_text("start", encoding="utf-8")
    else:
        spawn("start")


def request_stop() -> None:
    RS.home().mkdir(parents=True, exist_ok=True)
    stop_file().write_text("stop", encoding="utf-8")


def main(argv: list) -> int:
    what = argv[0] if argv else "status"
    s = Settings.load()
    out = lambda line: print(line, flush=True) if sys.stdout else None
    if what == "status":
        out(json.dumps(read_status(), indent=2))
        return 0
    if what == "stop":
        request_stop()
        return 0
    if what in ("move", "draft", "upload", "youtube", "connect", "tracks"):
        from .recordings import main as afterwards
        return afterwards(argv, s.recording, out)
    if what not in ("setup", "start", "watch"):
        out(__doc__)
        return 2
    from .single import acquire
    if not acquire(MUTEX, wait=2.0):
        out("The recorder is already running.")
        return 1
    stop_file().unlink(missing_ok=True)
    if what == "setup":
        try:
            setup(s.recording, out)
        except Exception as e:                                   # noqa: BLE001
            out(str(e) if isinstance(e, Problem) else f"Setting up failed: {type(e).__name__}: {e}")
            return 1
        return 0
    now_file().unlink(missing_ok=True)
    rec = Recorder(for_recording(s), s.port, load=lambda: for_recording(Settings.load()), finished=move_soon)
    return rec.once() if what == "start" else rec.watch()
