"""Hands-free: say "Hi Bono" (the engineer's name) and ask. Windows' offline speech recogniser listens for the name in a
process of its own (ears.ps1); all other talk is matched on this PC and forgotten. Only the question that follows the name
becomes a clip, which then goes the same way as a push-to-talk question and is deleted after it."""
from __future__ import annotations

import re
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional

FLAGS = 0x08000000 if sys.platform == "win32" else 0
HELLO = ("hi", "hey", "hello", "okay")


NEVER = "(?!)"
# How dictation writes a greeting and the name when it takes them for plain talk ("the Bonno", "high Bonnell"), found with
# recordings of several voices. Not the words that are really said in a race: bonus, bonnet.
LIKE = {"bono": r"^\W*(hi|hey|hello|okay|high|the|thigh|a|i|hay|tie)\W+(bonn?[oa]\w*|bah?no\w*|bonnell?|bow no)\b"}


def clean(name: str) -> str:
    return re.sub(r"[^\w' ]", "", name).strip().lower() or "engineer"


def sounds(name: str) -> list[str]:
    """The name, and spellings that make the recogniser expect its short first vowel too: BOH-no, but also BON-oh, BAH-no."""
    out = [name]
    m = re.fullmatch(r"([^aeiou\W]+)([aeiou])([^aeiou\W])([aeiou]\w*)", name)
    if m:
        out.append(f"{m[1]}{m[2]}{m[3]}{m[3]}{m[4]}")
        if m[2] == "o":
            out.append(f"{m[1]}ah{m[3]}{m[4]}")
    return out


def phrases(name: str) -> list[str]:
    """What wakes the engineer: a greeting and its name ("hi bono"); without a name, "engineer"."""
    return [f"{h} {n}" for n in sounds(clean(name)) for h in HELLO]


def strip_wake(text: str) -> str:
    """The question without the greeting that woke the engineer, however the name was spelled ("Hi, Bonno. How much
    fuel?" -> "How much fuel?"). Only for clips known to start with it."""
    m = re.match(r"^\W*(?:hi|hey|hello|okay|ok|high)\b[\s,.!]*[\w']+[\s,.!?:-]*", text, re.I)
    return text[m.end():].strip() if m else text.strip()


class Ears:
    """Runs the listener and restarts it if the microphone goes away. `on_wake()`: the name was said alone, the question
    comes next. `on_ask(path, named)`: a question, already recorded; `named`: it starts with the name. `busy()`: True while push-to-talk is recording."""
    RETRY_S = 10.0

    def __init__(self, ff: str, mic: Callable[[], str], name: str, on_wake: Callable[[], None], on_ask: Callable[[Path, bool], None],
                 confidence: float = 0.55, busy: Callable[[], bool] = lambda: False, source: str = "", popen=subprocess.Popen):
        self.ff, self.mic, self.name, self.on_wake, self.on_ask = ff, mic, name, on_wake, on_ask
        self.confidence, self.busy, self.source, self.popen = confidence, busy, source, popen
        self.proc: Optional[subprocess.Popen] = None
        self.dir = Path(tempfile.mkdtemp(prefix="stintradio_ears_"))
        self.stop_flag, self.ready, self.error = False, False, ""

    def command(self) -> list:
        src = self.source or f'-f dshow -audio_buffer_size 50 -i "audio={self.mic()}"'
        return ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                str(Path(__file__).with_name("ears.ps1")), "-ffmpeg", self.ff, "-source", src,
                "-names", "|".join(phrases(self.name)), "-outdir", str(self.dir), "-confidence", f"{self.confidence:g}",
                "-like", LIKE.get(clean(self.name), NEVER), "-parent", str(os.getpid())]

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while not self.stop_flag:
            try:
                low = 0x00004000 if sys.platform == "win32" else 0            # BELOW_NORMAL_PRIORITY_CLASS
                self.proc = self.popen(self.command(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       text=True, encoding="utf-8", errors="replace", creationflags=FLAGS | low)
                if self.stop_flag:                   # stopped while it was starting
                    self.proc.kill()
                for line in self.proc.stdout:
                    if line.startswith("@@"):
                        self.handle(line[2:].strip())
            except Exception as e:                   # no microphone, no PowerShell: tried again, never the end of the coach
                self.error = f"{type(e).__name__}: {e}"[:200]
            self.ready = False
            t = time.monotonic() + self.RETRY_S
            while not self.stop_flag and time.monotonic() < t:
                time.sleep(0.2)
        shutil.rmtree(self.dir, ignore_errors=True)

    def handle(self, line: str) -> None:
        what, _, rest = line.partition(" ")
        if what in ("wake", "ask", "said", "near", "talk"):  # that the name was heard and how surely, never the words: for tuning
            from .voice import play_log
            play_log(f"heard {what}" + (f" {rest} (needs {self.confidence:g})" if what == "near" else f" {rest}" if what == "talk" else ""))
        if what == "ready":
            self.ready, self.error = True, ""
        elif what == "error":
            self.error = rest[:200]
        elif what == "wake" and not self.stop_flag and not self.busy():
            self.on_wake()
        elif what in ("ask", "said"):
            if self.stop_flag or self.busy():        # the same words are already being recorded with the button
                Path(rest).unlink(missing_ok=True)
            else:
                threading.Thread(target=self.on_ask, args=(Path(rest), what == "ask"), daemon=True).start()

    def stop(self) -> None:
        self.stop_flag = True
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()                         # ffmpeg ends with it: nobody reads its output any more
