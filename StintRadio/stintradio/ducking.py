"""Lower the game's volume while the engineer speaks, so the voice can be heard (and so it is clear in a recorded video).

Only the game's own audio session is turned down (Windows' per-program volume, the one in the volume mixer); everything else,
and StintRadio's own voice, stay as they are. The volume is put back a moment after the last word, and a copy of the original is
kept in a small file, so a crash while ducked is mended the next time StintRadio starts.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

GAME_EXES = ("rrre64.exe", "le mans ultimate.exe", "lmu.exe")
RELEASE_AFTER = 0.7            # seconds of quiet before the game's volume comes back (a gap between two clips does not pump it)


def _sessions():
    """The game's audio sessions as (volume interface), or [] when Windows' audio cannot be reached."""
    if sys.platform != "win32":
        return []
    try:
        from pycaw.pycaw import AudioUtilities
    except ImportError:
        return []
    out = []
    try:
        for s in AudioUtilities.GetAllSessions():
            p = getattr(s, "Process", None)
            if p is not None and p.name().lower() in GAME_EXES:
                out.append(s.SimpleAudioVolume)
    except Exception:
        return []
    return out


class Ducker:
    def __init__(self, db: float, state_file: Optional[Path] = None, sessions: Callable[[], list] = _sessions,
                 now: Callable[[], float] = time.monotonic) -> None:
        self.gain = 10 ** (-abs(db) / 20.0) if db else 1.0
        self.state_file, self.sessions, self.now = state_file, sessions, now
        self.lock = threading.Lock()
        self.holding, self.ducked, self.last = 0, False, 0.0
        self.saved: list = []                          # (volume interface, the volume it had)
        self.mend()
        if self.gain < 1.0:
            threading.Thread(target=self._run, daemon=True).start()

    # -- a crash while ducked leaves the game quiet: put it right
    def mend(self) -> None:
        if not (self.state_file and self.state_file.is_file()):
            return
        try:
            level = float(json.loads(self.state_file.read_text(encoding="utf-8")).get("volume", 1.0))
            for v in self.sessions():
                v.SetMasterVolume(min(1.0, max(0.0, level)), None)
        except Exception:
            pass
        self.state_file.unlink(missing_ok=True)

    def _duck(self) -> None:
        got = self.sessions()
        self.saved = []
        for v in got:
            try:
                cur = float(v.GetMasterVolume())
                self.saved.append((v, cur))
                v.SetMasterVolume(max(0.0, cur * self.gain), None)
            except Exception:
                pass
        if self.saved and self.state_file:
            try:
                self.state_file.write_text(json.dumps({"volume": max(c for _, c in self.saved)}), encoding="utf-8")
            except OSError:
                pass
        self.ducked = bool(self.saved)

    def _restore(self) -> None:
        for v, cur in self.saved:
            try:
                v.SetMasterVolume(cur, None)
            except Exception:
                pass
        self.saved, self.ducked = [], False
        if self.state_file:
            self.state_file.unlink(missing_ok=True)

    def _run(self) -> None:
        while True:
            time.sleep(0.1)
            with self.lock:
                if self.ducked and not self.holding and self.now() - self.last >= RELEASE_AFTER:
                    self._restore()

    def hold(self) -> None:
        """Speech starts: turn the game down."""
        if self.gain >= 1.0:
            return
        with self.lock:
            self.holding += 1
            if not self.ducked:
                self._duck()

    def release(self) -> None:
        """Speech ended: the game comes back after a moment."""
        if self.gain >= 1.0:
            return
        with self.lock:
            self.holding = max(0, self.holding - 1)
            self.last = self.now()

    def close(self) -> None:
        with self.lock:
            self.holding = 0
            if self.ducked:
                self._restore()
