"""Things the driver asked for on the radio that the engineer cannot do yet, built while they drive.

A request becomes one sandboxed improvement round (dev-plugin/scripts/kdev.py loop --task ...): a headless Claude session
works on its own git worktree and branch, with tests and a smoke check, never touching the running app. When the round
passes, its branch is merged into this checkout (always a merge commit, so it can be reverted), the tests run again
here, and StintRadio restarts itself without a window so the game keeps the focus. After the restart the engineer says
what is new. A round that fails or tests that fail here change nothing that runs.

When the code moved on while a feature was being built and the two overlap, the round is brought up to date in its own
worktree (kdev.py round update: Claude settles the overlap, every check runs again) and merged after that. When files it
needs have edits here that are not committed, the finished build is kept ("ready") and tried again every minute, also after
a restart.

A restart in the middle of a build (from the control panel, say) does not stop or lose it: the next StintRadio reads
builds.json, waits for the round that is still going and merges it, builds it again if it died, and carries on with the queue.

Builds run one at a time; requests made meanwhile wait in order. Everything is written to builds.json and builds/*.log in
the data folder."""
from __future__ import annotations

import json
import os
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
RETRY_S = 60.0                                              # how often a finished build looks whether its files are free
KEEP_S = 24 * 3600.0                                        # an unfinished request older than this is not taken up again
READY = "ready, waiting for files that are being edited"


def _run(cmd, cwd, timeout=900):
    r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, creationflags=NO_WINDOW)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def rounds_dir() -> Path:
    """Where kdev.py keeps the sandboxes (the same rule as there)."""
    return Path(os.environ.get("KERBAPEX_ROUNDS") or Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "KerbApex" / "rounds")


def still_going(rid: str) -> bool:
    """Whether kdev.py is working on this round now: it holds <id>.running open, which Windows refuses to delete."""
    try:
        (rounds_dir() / f"{rid}.running").unlink(missing_ok=True)
        return False
    except OSError:
        return True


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
        self.ready: list[dict] = []                         # built and checked; files they need have uncommitted edits
        self.start_thread = start_thread
        self._thread: Optional[threading.Thread] = None
        self._left = self._unfinished()                     # what the last StintRadio was at when it ended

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
            for w in self.ready:
                parts.append(f"Build '{w['want']}': {w['result']}.")
            for w in self.done[-3:]:
                parts.append(f"Build '{w['want']}': {w['result']}.")
        return " ".join(parts)

    def request(self, want: str) -> str:
        """Queue a build; returns what the engineer adds to the reply."""
        want = " ".join(str(want).split())[:400]
        self._take_up()
        with self.lock:
            if any(w["want"].lower() == want.lower() for w in self.queue + self.ready + ([self.current] if self.current else [])):
                return "That one is already being built."
            w = {"want": want, "asked": time.time(), "started": 0.0, "result": "waiting"}
            self.queue.append(w)
            ahead = len(self.queue) - 1 + (1 if self.current else 0)
            self._save()
            self._start()
        return "It's queued behind another build." if ahead else ""

    # ---- the work ------------------------------------------------------------------------------------------------
    def _start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._work, daemon=True)
            if self.start_thread:
                self._thread.start()

    def _next(self) -> Optional[dict]:
        """What to work on: a finished build whose files are free, else the next request."""
        def free(r: dict) -> bool:
            try:
                return not self.blocked(r["branch"])
            except Exception:                                # git is busy or the branch is gone: look again later
                return False
        w = next((r for r in list(self.ready) if free(r)), None)
        with self.lock:
            if w is not None:
                self.ready.remove(w)
            elif self.queue:
                w = self.queue.pop(0)
                w["started"] = w["started"] or time.time()
            self.current = w
            if w is None and not self.ready:
                self._thread = None                          # nothing left: the next request starts a new thread
            self._save()
        return w

    def _work(self) -> None:
        while True:
            w = self._next()
            if w is None:
                if not self.ready:
                    return
                time.sleep(RETRY_S)
                continue
            try:
                live = self.land(w) if w["result"] == READY else self.pick_up(w) if w.get("round") else self.build(w)
            except Exception as e:
                w["result"] = f"failed ({str(e)[:120]})"
                live = False
            with self.lock:
                (self.ready if w["result"] == READY else self.done).append(w)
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
        with self.lock:
            w["round"] = time.strftime("%Y%m%d-%H%M%S") + "-auto1"          # known from the start: a restart finds it again
            self._save()
        rc, out = self.run([venv_python(), str(KDEV), "loop", "--rounds", "1", "--go", "--app", "stintradio",
                            "--id", w["round"], "--task", task],
                           self.repo, 3900)
        (logs / f"{time.strftime('%Y%m%d-%H%M%S')}.log").write_text(f"{w['want']}\n\n{out}", encoding="utf-8")
        m = re.search(r"## Round \d+: (\S+)", out)
        rep = re.search(r"report: (.+ROUND_REPORT\.md)", out)
        if not m or not rep:
            w["result"] = "failed (the build did not run)"
            self.say(f"The build for {w['want']} didn't run. Nothing changed.")
            return False
        return self._judge(w, m.group(1), Path(rep.group(1).strip()))

    def pick_up(self, w: dict) -> bool:
        """A build the last StintRadio was at: wait for it if it is still going, then carry on where that one stopped."""
        rid = w["round"]
        while still_going(rid) and time.time() < w["started"] + 3900:
            time.sleep(5.0)
        report = rounds_dir() / rid / "ROUND_REPORT.md"
        if report.is_file():
            rc, out = self.run(["git", "log", "--merges", "--oneline", "-1", f"--grep=improve/{rid}"], self.repo, 60)
            if rc == 0 and out.strip():
                w["result"] = "live"                        # merged before the restart: it is running already
                return False
            return self._judge(w, rid, report)
        if w.get("again"):
            w["result"] = "failed (the build was cut off twice)"
            self.say(f"The build for {w['want']} was cut off. Nothing changed.")
            return False
        w["again"], w["started"] = True, time.time()        # it died with the last StintRadio: once more from the start
        return self.build(w)

    def _judge(self, w: dict, rid: str, report: Path) -> bool:
        """A finished round: merged when its checks passed and it changed something."""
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
        return self.land(w)

    def blocked(self, branch: str) -> list[str]:
        """The files the branch changes that have uncommitted edits here (git would refuse the merge). Anything staged blocks too."""
        def files(*cmd) -> set:
            rc, out = self.run(["git", "-c", "core.quotepath=off", *cmd], self.repo, 60)
            if rc != 0:
                raise RuntimeError(f"git {cmd[0]}: {out.strip()[-80:]}")
            return {ln.strip() for ln in out.splitlines() if ln.strip() and not ln.startswith("warning:")}
        here = files("diff", "--name-only", "HEAD") | files("ls-files", "--others", "--exclude-standard", "--full-name")
        return sorted(here & files("diff", "--name-only", f"HEAD...{branch}") | files("diff", "--name-only", "--cached"))

    def _merge(self, branch: str) -> bool:
        rc, _ = self.run(["git", "merge", "--no-ff", "--no-edit", branch], self.repo, 120)
        if rc != 0:
            self.run(["git", "merge", "--abort"], self.repo, 60)
        return rc == 0

    def _update(self, w: dict) -> bool:
        """Bring the round up to date with the code here, in its own worktree, and check it again."""
        rid = w["branch"].split("/", 1)[1]
        rc, out = self.run([venv_python(), str(KDEV), "round", "update", rid, "--app", "stintradio"], self.repo, 2400)
        (self.folder / "builds" / f"{time.strftime('%Y%m%d-%H%M%S')}-update.log").write_text(f"{w['want']}\n\n{out}",
                                                                                           encoding="utf-8")
        rep = re.search(r"report: (.+ROUND_REPORT\.md)", out)
        report = Path(rep.group(1).strip()) if rc == 0 and rep else None
        return bool(report and report.is_file()
                    and "all checks passed" in report.read_text(encoding="utf-8", errors="replace"))

    def land(self, w: dict) -> bool:
        """Merge a build that passed its checks; True when it is in and the tests pass here."""
        for attempt in range(3):                            # the code here can move on again during an update
            if self.blocked(w["branch"]):
                if not w.get("told"):
                    w["told"] = True
                    self.say(f"The build for {w['want']} is ready, but its files are being edited. It goes in once they're saved.")
                w["result"] = READY
                return False
            if self._merge(w["branch"]):
                break
            if attempt == 2 or not self._update(w):
                w["result"] = "built but could not be combined with other changes, not applied"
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
        self._take_up()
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

    def _unfinished(self) -> list[dict]:
        """The rows of builds.json that were not done yet."""
        try:
            rows = json.loads((self.folder / "builds.json").read_text(encoding="utf-8"))
            rows = [r for r in rows if r.get("want") and time.time() - r.get("asked", time.time()) < KEEP_S]
            return [r for r in rows if r["result"] == READY and r.get("branch")
                    or r["result"] == "waiting" and (r.get("round") or not r["started"])]
        except (OSError, ValueError, AttributeError, TypeError, KeyError):
            return []

    def _take_up(self) -> None:
        """Carry on with what the last StintRadio left: finished builds waiting for their files, the build it was at, the queue."""
        with self.lock:
            rows, self._left = self._left, []
            if not rows:
                return
            self.ready += [r for r in rows if r["result"] == READY]
            self.queue[:0] = sorted((r for r in rows if r["result"] != READY), key=lambda r: not r.get("round"))
            self._save()
            self._start()

    def _save(self) -> None:
        try:
            rows = self.done[-20:] + self.ready + ([self.current] if self.current else []) + self.queue
            (self.folder / "builds.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        except OSError:
            pass
