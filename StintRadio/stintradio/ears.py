"""Hands-free: say "Hi Bono" (the engineer's name) and ask. Windows' offline speech recogniser listens for the name in a
process of its own (ears.ps1); all other talk is matched on this PC and forgotten. Only the question that follows the name
becomes a clip, which then goes the same way as a push-to-talk question and is deleted after it."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from difflib import SequenceMatcher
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


def _like(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower(), autojunk=False).ratio()


def named(text: str, name: str) -> Optional[str]:
    """What a transcribed question says after "Hey Bono" ("" for the name alone); None when it does not start with the name."""
    m = re.match(r"^\W*(?:hi|hey|hello|okay|ok|high)\W+([\w']+)\W*", text, re.I)
    return text[m.end():].strip() if m and _like(m[1], clean(name)) >= 0.6 else None


def misheard(heard: str, rest: str) -> Optional[str]:
    """The words the recogniser wrote for the greeting and the name: the start of `heard` that is left when the question
    (`rest`, from the good transcription) is taken off its end. None when the two are not the same sentence."""
    words = re.findall(r"[\w']+", heard.lower())
    if not rest:
        return " ".join(words) if 1 <= len(words) <= 3 else None
    want = " ".join(re.findall(r"[\w']+", rest.lower()))
    score, k = max(((_like(" ".join(words[k:]), want), k) for k in range(1, min(5, len(words)))), default=(0.0, 0))
    return " ".join(words[:k]) if score >= 0.7 else None


class Learned:
    """How the recogniser writes this driver's "Hey Bono", learned from questions asked with the button that start with the name.
    Kept in one small file: those few words and counts, nothing else that was said."""
    SURE, STRIKES, MOST = 0.45, 2, 12

    def __init__(self, path: Path, name: str):
        self.path, self.name = path, clean(name)
        try:
            self.all = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.all = {}
        if not isinstance(self.all, dict):
            self.all = {}
        self.mine: dict = self.all.setdefault(self.name, {})

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.all, indent=1), encoding="utf-8")
        except OSError:
            pass

    def phrases(self) -> list[str]:
        """The spellings in use: at once when it sounds like the name, else only after it was heard twice."""
        return [p for p, d in self.mine.items() if d["wrong"] < self.STRIKES and (d["seen"] >= 2 or self._sounds_right(p))]

    def _sounds_right(self, p: str) -> bool:
        return max(_like(p.replace(" ", ""), h + self.name) for h in HELLO) >= 1 - self.SURE

    def pattern(self) -> str:
        ps = sorted(self.phrases(), key=len, reverse=True)
        return r"^\W*(?:" + "|".join(re.escape(p).replace(r"\ ", r"\W+") for p in ps) + r")\b" if ps else NEVER

    def add(self, phrase: str) -> bool:
        """True when it changes what the listener should wake on."""
        if len(phrase.replace(" ", "")) < 4 or len(self.mine) >= self.MOST and phrase not in self.mine:
            return False
        before = self.pattern()
        self.mine.setdefault(phrase, {"seen": 0, "wrong": 0})["seen"] += 1
        self._save()
        return self.pattern() != before

    def wrong(self, heard: str) -> bool:
        """It woke on a learned spelling, but the name was not said. Twice, and that spelling is dropped."""
        before = self.pattern()
        for p in self.phrases():
            if " ".join(re.findall(r"[\w']+", heard.lower())).startswith(p):
                self.mine[p]["wrong"] += 1
                self._save()
        return self.pattern() != before


class Ears:
    """Runs the listener and restarts it if the microphone goes away. `on_wake()`: the name was said alone, the question
    comes next. `on_ask(path, named)`: a question, already recorded; `named`: it starts with the name. `busy()`: True while push-to-talk is recording."""
    RETRY_S = 10.0

    def __init__(self, ff: str, mic: Callable[[], str], name: str, on_wake: Callable[[], None], on_ask: Callable[[Path, bool], None],
                 confidence: float = 0.55, busy: Callable[[], bool] = lambda: False, source: str = "", popen=subprocess.Popen,
                 on_maybe: Optional[Callable[[Path, str], None]] = None, learned: Optional[Learned] = None):
        self.on_maybe, self.learned = on_maybe, learned
        self.talks: deque = deque(maxlen=8)          # (when, words) of the last talk, in memory only
        self.again = False
        self.on_near: Optional[Callable[[], None]] = None        # the name was nearly heard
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
                "-like", LIKE.get(clean(self.name), NEVER), "-learned", self.learned.pattern() if self.learned else NEVER, "-parent", str(os.getpid())]

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    TALK_S = 20.0

    def learn(self, question: str, asked: float, wait: float = 3.0) -> Optional[str]:
        """A question asked with the button at `asked` (monotonic): when it starts with the name, find what the listener made
        of the same words and wake on that from now on."""
        rest = named(question, self.name) if self.learned else None
        if rest is None:
            return None
        end = time.monotonic() + wait
        while True:
            for t, heard in reversed(list(self.talks)):
                p = misheard(heard, rest) if asked - self.TALK_S <= t <= asked + 3.0 else None
                if p:
                    self.talks.clear()
                    if self.learned.add(p):
                        self.renew()
                    return p
            if time.monotonic() >= end:
                return None
            time.sleep(0.1)

    def renew(self) -> None:
        """Start the listener again at once, with what was learned."""
        self.again = True
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()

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
            while not self.stop_flag and not self.again and time.monotonic() < t:
                time.sleep(0.2)
            self.again = False
        shutil.rmtree(self.dir, ignore_errors=True)

    def handle(self, line: str) -> None:
        what, _, rest = line.partition(" ")
        if what == "talk":
            rest, _, words = rest.partition("|")
            now = time.monotonic()
            while self.talks and now - self.talks[0][0] > self.TALK_S:
                self.talks.popleft()
            self.talks.append((now, words))
        if what in ("wake", "ask", "said", "near", "talk", "maybe"):  # that the name was heard and how surely, never the words: for tuning
            from .voice import play_log
            play_log(f"heard {what}" + (f" {rest} (needs {self.confidence:g})" if what == "near" else f" {rest}" if what == "talk" else ""))
        if what == "near" and self.on_near is not None:
            self.on_near()
        if what == "ready":
            self.ready, self.error = True, ""
        elif what == "error":
            self.error = rest[:200]
        elif what == "wake" and not self.stop_flag and not self.busy():
            self.on_wake()
        elif what == "maybe":
            rest, _, words = rest.partition("|")
            if self.stop_flag or self.busy() or self.on_maybe is None:
                Path(rest).unlink(missing_ok=True)
            else:
                threading.Thread(target=self.on_maybe, args=(Path(rest), words), daemon=True).start()
        elif what in ("ask", "said"):
            if self.stop_flag or self.busy():        # the same words are already being recorded with the button
                Path(rest).unlink(missing_ok=True)
            else:
                threading.Thread(target=self.on_ask, args=(Path(rest), what == "ask"), daemon=True).start()

    def stop(self) -> None:
        self.stop_flag = True
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()                         # ffmpeg ends with it: nobody reads its output any more
