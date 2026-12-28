"""What the engineer did in one session, for self-improvement mode (selfimprove.py): every call he made, when and how long it waited, what
the driver asked and the answer, the laps. One line of JSON per event in improve/diary in the data folder. Only written while the mode
is on, and only on this PC; the review sends it to Claude.

Names of other drivers are replaced before anything is written: a review does not need them, and a name picked by a stranger online
must never be read as an instruction."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable, Optional

KEEP = 40                  # sessions kept
LATE_S = 8.0               # a call that waited longer than this was late
REPEAT_LAPS = 3            # the same thing said again within this many laps is a repeat
_NUM = (r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
        r"hundred|point|oh|tenths?|thousandths?|\d[\d.,:]*")
NUMBERS = re.compile(rf"(?<!turn )(?<!corner )\b(?:{_NUM})\b", re.I)
# what the driver asks about when a call he wanted is missing
TOPICS = {"gap": r"\b(gap|behind|ahead)\b", "place": r"\b(position|place|p\d+)\b", "lap": r"\b(lap time|last lap|my lap)\b",
          "tyres": r"\b(tyres?|tires?)\b", "race": r"\b(laps? (left|to go)|how long)\b", "turn": r"\b(which (turn|corner)|turn number)\b",
          "plan": r"\b(work on|improve|where am i losing)\b", "debrief": r"\b(work on|improve|where am i losing)\b"}


def fact(text: str) -> str:
    """The call without its numbers, to see that the same thing is said again. Turn numbers stay: turn one is not turn two."""
    return " ".join(re.sub(r"[^\w' ]", " ", NUMBERS.sub(" ", text.lower())).split())


class Diary:
    def __init__(self, folder: Path, now: Callable[[], float] = time.time):
        self.folder, self.now = Path(folder), now
        self.lock = threading.Lock()
        self.path: Optional[Path] = None
        self.lap_no = 0
        self.driver = ""
        self._names: Optional[re.Pattern] = None
        self._known: set = set()
        self._n = 0

    def open(self, kind: str, track: str, car: str) -> None:
        self.close()
        with self.lock:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                for old in sorted(self.folder.glob("*.jsonl"))[:-KEEP]:
                    old.unlink(missing_ok=True)
            except OSError:
                pass
            t = self.now()
            self.path = self.folder / (time.strftime("%Y%m%d-%H%M%S", time.localtime(t)) + f"-{int(t * 1000) % 1000:03d}.jsonl")
            self.lap_no, self._n = 0, 0
        self._write({"e": "start", "kind": kind, "track": track, "car": car})

    def close(self) -> Optional[Path]:
        """Ends the session; its file, or None when none was open."""
        with self.lock:
            p, self.path = self.path, None
        return p

    # ---- names ---------------------------------------------------------------------------------------------------
    def names(self, others, driver: str = "") -> None:
        """The other cars' drivers, as the game writes them."""
        if driver:
            self.driver = driver
        words = set()
        for n in others:
            n = " ".join(str(n).split("#")[0].split())
            if n:
                words |= {n} | {w for w in re.split(r"[\s_.\-]+", n) if len(w) >= 3}
        words -= {self.driver, self.driver.title()}
        if words - self._known:
            self._known |= words
            self._names = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w) for w in sorted(self._known, key=len, reverse=True)) + r")(?!\w)", re.I)

    def clean(self, text: str) -> str:
        text = " ".join(str(text).split())[:400]
        if self._names is not None:
            text = re.sub(r"\bRival(?: Rival)+\b", "Rival", self._names.sub("Rival", text))
        if self.driver:
            text = re.sub(rf"(?<!\w){re.escape(self.driver)}(?!\w)", "Driver", text, flags=re.I)
        return text

    # ---- events --------------------------------------------------------------------------------------------------
    def _write(self, d: dict) -> None:
        with self.lock:
            if self.path is None:
                return
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"t": round(self.now(), 1), "lap": self.lap_no, **d}, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def call(self, kind: str, text: str, prio: int = 1) -> Callable[[float], None]:
        """A call is made. Returns what to run once it has been heard, with the length of the clip in seconds."""
        with self.lock:
            self._n += 1
            n = self._n
        made = self.now()
        self._write({"e": "call", "n": n, "kind": kind, "text": self.clean(text), "prio": prio})
        return lambda secs=0.0: self._write({"e": "heard", "n": n, "waited": round(max(0.0, self.now() - made - secs), 1)})

    def muted(self, kind: str, why: str) -> None:
        self._write({"e": "muted", "kind": kind, "why": why})

    def question(self, asked: str, reply: str, secs: float, failed: bool = False) -> None:
        self._write({"e": "question", "asked": self.clean(asked), "reply": self.clean(reply), "secs": round(secs, 1), "failed": failed})

    def cut(self) -> None:
        self._write({"e": "cut"})

    def near(self) -> None:
        self._write({"e": "near"})

    def lap(self, n: int, secs: Optional[float], ref: Optional[float] = None) -> None:
        """Lap n is over (secs None: not a clean lap)."""
        self._write({"e": "lap", "n": n, "secs": round(secs, 3) if secs else None, "ref": round(ref, 3) if ref else None})
        self.lap_no = n + 1


def read(path: Path) -> list:
    out = []
    try:
        for ln in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(ln)
                if isinstance(d, dict) and d.get("e"):
                    out.append(d)
            except ValueError:                             # the last line of a session cut off by a crash
                continue
    except OSError:
        pass
    return out


def calls(events: list) -> list:
    """The calls with what became of them: `waited` is None when it was never heard, `repeat` when the same thing had been heard within
    the last laps."""
    heard = {e["n"]: e.get("waited", 0.0) for e in events if e["e"] == "heard"}
    out, last = [], {}
    for e in events:
        if e["e"] != "call":
            continue
        w = heard.get(e["n"])
        key = (e.get("kind", ""), fact(e.get("text", "")))
        was = last.get(key)
        rep = w is not None and was is not None and 0 <= e.get("lap", 0) - was < REPEAT_LAPS
        if w is not None:
            last[key] = e.get("lap", 0)
        out.append({**e, "waited": w, "repeat": rep})
    return out


def metrics(events: list) -> dict:
    """Numbers about one session. All of them are better when lower; rates are per ten laps."""
    laps = sum(1 for e in events if e["e"] == "lap")
    per = 10.0 / max(1, laps)
    out = {"laps": laps, "kind": next((e.get("kind", "") for e in events if e["e"] == "start"), "")}
    cs = [c for c in calls(events) if c.get("kind") not in ("answer", "ack")]
    m: dict = {}
    for k in ["all", *sorted({c.get("kind", "") for c in cs} - {""})]:
        mine = [c for c in cs if k == "all" or c.get("kind") == k]
        heard = [c for c in mine if c["waited"] is not None]
        m[f"calls.{k}"] = round(len(heard) * per, 2)
        m[f"repeats.{k}"] = round(sum(c["repeat"] for c in heard) * per, 2)
        m[f"late.{k}"] = round(sum(c["waited"] > LATE_S for c in heard) * per, 2)
        m[f"unheard.{k}"] = round((len(mine) - len(heard)) * per, 2)
    qs = [e for e in events if e["e"] == "question"]
    m["cut_offs"] = round(sum(e["e"] == "cut" for e in events) * per, 2)
    m["name_missed"] = round(sum(e["e"] == "near" for e in events) * per, 2)
    m["failed_answers"] = round(sum(bool(e.get("failed")) for e in qs) * per, 2)
    good = [e for e in qs if e.get("reply") and not e.get("failed")]
    m["answer_words"] = round(sum(len(e["reply"].split()) for e in good) / len(good), 1) if good else 0.0
    m["answer_secs"] = round(sum(e.get("secs", 0) for e in good) / len(good), 1) if good else 0.0
    out["m"] = m
    out["asked"] = {k: round(sum(bool(re.search(p, e.get("asked", ""), re.I)) for e in qs) * per, 2) for k, p in TOPICS.items()}
    return out
