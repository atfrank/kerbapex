"""Things the driver asked for on the radio that the engineer cannot do yet, built while they drive.

A request becomes one sandboxed improvement round (dev-plugin/scripts/kdev.py loop --task ...): a headless Claude session
works on its own git worktree and branch, with tests and a smoke check, never touching the running app. When the round
passes, its branch is merged into this checkout (always a merge commit, so it can be reverted), the tests run again
here, and StintRadio restarts itself without a window so the game keeps the focus. After the restart the engineer says
what is new. A round that fails, a merge that conflicts or tests that fail here change nothing that runs.

Builds run one at a time; requests made meanwhile wait in order. Everything is written to builds.json and builds/*.log in
the data folder."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .config import data_dir

HOME = Path(__file__).resolve().parents[1]                 # the StintRadio folder
REPO = HOME.parent
KDEV = REPO / "dev-plugin" / "scripts" / "kdev.py"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
ANNOUNCE = "build_live.json"


def _run(cmd, cwd, timeout=900):
    r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=NO_WINDOW)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def venv_python() -> str:
    for p in (HOME / ".venv" / "Scripts" / "python.exe", HOME / ".venv" / "bin" / "python"):
        if p.is_file():
            return str(p)
    return sys.executable


def relaunch() -> None:
    """Start a fresh StintRadio once this one has gone: no console window (pythonw), so a fullscreen game keeps the focus."""
    py = Path(venv_python())
    pyw = py.with_name("pythonw.exe")
    exe = str(pyw if pyw.is_file() else py)
    code = ("import time,urllib.request,subprocess,sys\n"
            "for _ in range(60):\n"
            "    try:\n"
            "        urllib.request.urlopen('http://127.0.0.1:6420/api/health',timeout=1); time.sleep(0.5)\n"
            "    except Exception:\n"
            "        break\n"
            f"subprocess.Popen([{exe!r},'-m','stintradio','--start'],cwd={str(HOME)!r},creationflags=0x08000208)\n")
    flags = 0x00000008 | 0x00000200 | NO_WINDOW                  # detached, own process group, no window
    try:
        subprocess.Popen([exe, "-c", code], cwd=str(HOME), creationflags=flags | 0x01000000)   # and out of our job
    except OSError:
        subprocess.Popen([exe, "-c", code], cwd=str(HOME), creationflags=flags)


class Wishes:
    def __init__(self, say: Callable[[str], None], quit_app: Optional[Callable[[], None]] = None, run=_run,
                 folder: Optional[Path] = None, repo: Path = REPO, start_thread: bool = True):
        self.say, self.quit_app, self.run, self.repo = say, quit_app, run, repo
        self.folder = folder or data_dir()
        self.lock = threading.Lock()
        self.queue: list[dict] = []
        self.current: Optional[dict] = None
        self.done: list[dict] = []
        self.start_thread = start_thread
        self._thread: Optional[threading.Thread] = None

    # ---- what the driver hears and the engineer knows ------------------------------------------------------------
    def status(self) -> str:
        """One line for the engineer's facts."""
        with self.lock:
            parts = []
            if self.current:
                mins = (time.time() - self.current["started"]) / 60
                parts.append(f"Being built now ({mins:.0f} minutes so far): {self.current['want']}.")
            if self.queue:
                parts.append("Waiting to be built: " + "; ".join(w["want"] for w in self.queue) + ".")
            for w in self.done[-3:]:
                parts.append(f"Build '{w['want']}': {w['result']}.")
        return " ".join(parts)

    def request(self, want: str) -> str:
        """Queue a build; returns what the engineer adds to the reply."""
        want = " ".join(str(want).split())[:400]
        with self.lock:
            if any(w["want"].lower() == want.lower() for w in self.queue + ([self.current] if self.current else [])):
                return "That one is already being built."
            w = {"want": want, "asked": time.time(), "started": 0.0, "result": "waiting"}
            self.queue.append(w)
            ahead = len(self.queue) - 1 + (1 if self.current else 0)
            self._save()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, daemon=True)
                if self.start_thread:
                    self._thread.start()
        return "It's queued behind another build." if ahead else ""

    # ---- the work ------------------------------------------------------------------------------------------------
    def _work(self) -> None:
        while True:
            with self.lock:
                if not self.queue:
                    self.current = None
                    self._save()
                    return
                self.current = w = self.queue.pop(0)
                w["started"] = time.time()
                self._save()
            try:
                live = self.build(w)
            except Exception as e:
                w["result"] = f"failed ({str(e)[:120]})"
                live = False
            with self.lock:
                self.done.append(w)
                self.current = None
                self._save()
            if live:
                self.go_live(w)
                return                                  # the restart ends this process; the queue is in builds.json

    def build(self, w: dict) -> bool:
        """One round for the request; True when it is merged and the tests pass here."""
        logs = self.folder / "builds"
        logs.mkdir(parents=True, exist_ok=True)
        task = (f"The driver asked on the team radio, while racing: \"{w['want']}\". StintRadio cannot do that yet. Build it "
                "so the race engineer can do it (spoken on the radio and/or shown where it fits), small and safe, with tests. "
                "It goes live automatically mid-race if the checks pass, so do not break anything that works today.")
        rc, out = self.run([venv_python(), str(KDEV), "loop", "--rounds", "1", "--go", "--app", "stintradio", "--task", task],
                           self.repo, 3900)
        (logs / f"{time.strftime('%Y%m%d-%H%M%S')}.log").write_text(f"{w['want']}\n\n{out}", encoding="utf-8")
        m = re.search(r"## Round \d+: (\S+)", out)
        rep = re.search(r"report: (.+ROUND_REPORT\.md)", out)
        if not m or not rep:
            w["result"] = "failed (the build did not run)"
            self.say(f"The build for {w['want']} didn't run. Nothing changed.")
            return False
        rid, report = m.group(1), Path(rep.group(1).strip())
        w["branch"] = f"improve/{rid}"
        text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
        if "all checks passed" not in text:
            w["result"] = "built but its checks failed, not applied"
            self.say(f"The build for {w['want']} failed its checks. Nothing changed.")
            return False
        rc, log = self.run(["git", "log", "--oneline", f"HEAD..{w['branch']}"], self.repo, 60)
        if rc != 0 or not log.strip():
            w["result"] = "no change was made"
            self.say(f"The build for {w['want']} came back empty. Nothing changed.")
            return False
        rc, out = self.run(["git", "merge", "--no-ff", "--no-edit", w["branch"]], self.repo, 120)
        if rc != 0:
            self.run(["git", "merge", "--abort"], self.repo, 60)
            w["result"] = "built but could not be merged, not applied"
            self.say(f"The build for {w['want']} clashes with other changes. Nothing changed.")
            return False
        rc, out = self.run([venv_python(), "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"], self.repo / "StintRadio", 900)
        if rc != 0:
            self.run(["git", "revert", "-m", "1", "--no-edit", "HEAD"], self.repo, 120)
            w["result"] = "merged but tests failed here, reverted"
            self.say(f"The build for {w['want']} broke a test, so I took it out again. Nothing changed.")
            return False
        w["result"] = "live"
        return True

    def go_live(self, w: dict) -> None:
        """Restart now with the new code; the next StintRadio says what is new and carries on with the queue."""
        (self.folder / ANNOUNCE).write_text(json.dumps({"want": w["want"], "queue": [q["want"] for q in self.queue]}),
                                            encoding="utf-8")
        self.say(f"New feature ready: {w['want']}. Restarting the radio, back in ten seconds.")
        time.sleep(6)                                   # let that be said
        if self.quit_app is not None:
            relaunch()
            self.quit_app()

    def resume(self) -> Optional[str]:
        """After a restart: what to announce, and the requests that were still waiting go back in the queue."""
        p = self.folder / ANNOUNCE
        if not p.is_file():
            return None
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            d = {}
        p.unlink(missing_ok=True)
        for want in d.get("queue") or []:
            self.request(want)
        return f"The radio's back. New: {d['want']}." if d.get("want") else None

    def _save(self) -> None:
        try:
            rows = self.done[-20:] + ([self.current] if self.current else []) + self.queue
            (self.folder / "builds.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        except OSError:
            pass
