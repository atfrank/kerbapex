"""The Improve tab of the KerbApex control panel: self-improvement mode (selfimprove.py) on or off, what it is trying, and what it did."""
from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from .config import Settings

BG, CARD, TEXT, DIM, GOOD, WARN = "#0b0e14", "#131824", "#f3f6fa", "#8794a6", "#34e089", "#ffc83d"
ABOUT = ("After a session of five laps or more, once you are not driving, the engineer looks at how he did: what he repeated, said too late, or could not "
         "answer. He tells you what he is going to try, tries it for one or two sessions, and keeps it only when it helped. Small things "
         "are tuned at once; other changes are built into the code, tested and put in by themselves, with a restart of the radio.\n"
         "While it is on, what is said on the radio, your questions included, is written down on this PC and sent to Claude for the review. "
         "Names of other drivers are left out. It uses your Claude usage: at most six reviews and one build a day.")


def state_line(v: Optional[dict]) -> tuple:
    """(what the mode is doing, colour)."""
    if v is None:
        return "Start StintRadio on the Control tab to see what it is doing.", DIM
    if not v.get("on"):
        return "Off", DIM
    if v.get("busy"):
        return "On: " + v["busy"], WARN
    if v.get("not_started"):
        return "On: waiting for the race engineer to start", GOOD
    e = v.get("trying")
    if e is None:
        return "On: nothing is being tried, waiting for the next session", GOOD
    return {"building": "On: building a change (only while you are not driving)",
            "undoing": "On: taking a change back (only while you are not driving)"}.get(
        e.get("state"), f"On: trying something, {len(e.get('trials') or [])} session{'' if len(e.get('trials') or []) == 1 else 's'} so far"), GOOD


def report(v: Optional[dict]) -> str:
    """What it is trying and what it did, newest first."""
    if v is None:
        return ""
    out = []
    e = v.get("trying")
    if e:
        out += ["NOW", f"  Found:   {e.get('found', '')}", f"  Trying:  {e.get('label', '')}", f"  He said: {e.get('say', '')}", ""]
    if v.get("error"):
        out += [f"Last problem: {v['error']}", ""]
    if v.get("history"):
        out.append("BEFORE")
        for h in v["history"]:
            out.append(f"  {time.strftime('%d %b %H:%M', time.localtime(h.get('at', 0)))}  {h.get('result', '').upper()}: {h.get('label', '')}"
                       + (f"\n                {h['why']}" if h.get("why") else ""))
    elif not e:
        out.append("Nothing yet. Turn it on and drive a session of at least five laps.")
    if "reviews_today" in v:
        out += ["", f"Today: {v['reviews_today']} of {v['reviews_a_day']} reviews, {v['builds_today']} of {v['builds_a_day']} builds."
                + ("" if v.get("can_build") else " Changes of the code need the source download and Build requests on.")]
    return "\n".join(out)


class ImproveTab(ttk.Frame):
    def __init__(self, book: ttk.Notebook, panel) -> None:
        super().__init__(book, style="Card.TFrame")
        self.panel, self.view, self.shown, self.asking = panel, None, None, False
        self.on = tk.BooleanVar(value=bool(panel.settings.live.self_improve))
        ttk.Checkbutton(self, text="Self-improvement mode", variable=self.on, command=self.switch).pack(anchor="w", padx=18, pady=(16, 2))
        self.line = tk.Label(self, text="…", bg=CARD, fg=DIM, anchor="w", font=("Segoe UI", 10, "bold"))
        self.line.pack(fill="x", padx=18, pady=(0, 6))
        tk.Label(self, text=ABOUT, bg=CARD, fg=DIM, justify="left", anchor="w", font=("Segoe UI", 9), wraplength=940).pack(fill="x", padx=18, pady=(0, 8))
        bar = ttk.Frame(self, style="Card.TFrame")
        bar.pack(fill="x", padx=18, pady=4)
        self.b_review = ttk.Button(bar, text="Look at the last session now", command=lambda: self.do("review"))
        self.b_keep = ttk.Button(bar, text="Keep this change", command=lambda: self.do("keep"))
        self.b_undo = ttk.Button(bar, text="Take it back", command=lambda: self.do("undo"))
        self.b_reset = ttk.Button(bar, text="Put everything it tuned back…", command=self.reset)
        for b in (self.b_review, self.b_keep, self.b_undo, self.b_reset):
            b.pack(side="left", padx=(0, 8))
        self.text = tk.Text(self, bg="#0d111a", fg=TEXT, relief="flat", font=("Consolas", 10), wrap="word", state="disabled")
        self.text.pack(fill="both", expand=True, padx=14, pady=(8, 12))
        self.after(600, self.refresh)

    def later(self, fn) -> None:
        try:
            self.after(0, fn)
        except tk.TclError:
            pass

    def do(self, what: str) -> None:
        def go() -> None:
            got = self.panel.api.safe("POST", "/api/improve", {"do": what}, timeout=8.0)
            if got is None and what in ("on", "off"):          # StintRadio is not running: write the file
                st = Settings.load()
                st.live.self_improve = what == "on"
                st.save()
                got = {"said": f"Self-improvement is {what}. It begins when StintRadio is started."}
            self.later(lambda: self.panel.say(got["said"] if got else "StintRadio's race engineer has to be running for that."))
            self._ask()
        threading.Thread(target=go, daemon=True).start()

    def switch(self) -> None:
        self.do("on" if self.on.get() else "off")

    def reset(self) -> None:
        if messagebox.askyesno("KerbApex", "Put every value back that self-improvement mode tuned?\n\nChanges to the code that were kept stay in.", parent=self):
            self.do("reset")

    def _ask(self) -> None:
        view = self.panel.api.safe("GET", "/api/improve", timeout=2.0)
        self.later(lambda: self._show(view))

    def _show(self, v: Optional[dict]) -> None:
        self.asking, self.view = False, v
        line, colour = state_line(v)
        self.line.config(text=line, fg=colour)
        if v is not None:
            self.on.set(bool(v.get("on")))
        trying = bool(v and (v.get("trying") or {}).get("state") == "trying")
        ready = bool(v and v.get("on") and not v.get("not_started"))
        for b, ok in ((self.b_review, ready and not trying and not v.get("busy")), (self.b_keep, trying), (self.b_undo, trying),
                      (self.b_reset, bool(v and not v.get("not_started")))):
            b.state(["!disabled" if ok else "disabled"])
        body = report(v)
        if body != self.shown:
            self.shown = body
            self.text.config(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("end", body)
            self.text.config(state="disabled")

    def refresh(self) -> None:
        if not self.asking and self.panel.book.select() == str(self):          # only while the tab is looked at
            self.asking = True
            threading.Thread(target=self._ask, daemon=True).start()
        self.after(2000, self.refresh)
