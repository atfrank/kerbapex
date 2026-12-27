"""Different ways to say the calls that come back all race long. The race watch and the engineer decide what is said and when;
this only changes the words, never what they mean or claim more than is known: a line that is not known here is said as it is. Each way is used
once before any comes back, so the same sentence is not heard twice in a row."""
from __future__ import annotations

import json
import random
import re
import threading
from collections import deque
from pathlib import Path
from typing import Optional

from .phrases import BANK, CALLS

LINES = [(re.compile(p), more) for p, more in CALLS]

EXCITED = {"flag", "gap", "traffic", "finish", "praise", "progress", "penalty", "place"}


def mood(kind: str, text: str) -> str:
    """"up" for what happens now or is worth being pleased about, "" for information."""
    return "up" if kind in EXCITED or "!" in text else ""


def opening(text: str) -> str:
    """How a sentence begins, to not begin two in a row alike (names and numbers left out)."""
    return " ".join(w.lower().strip(",.!?") for w in text.split()[:2] if "{" not in w)


class Wording:
    """Picks the words. Every way of a call is used once before any comes back, also over a restart (kept in `path`), and among the ways
    left it takes one that does not begin like the last few things said."""
    OPENINGS = 6

    def __init__(self, seed: Optional[int] = None, path: Optional[Path] = None):
        self.rng = random.Random(seed)
        self.path = path
        self.bags: dict = {}                       # call -> the numbers of the ways not used yet this round
        self.last: dict = {}
        self.begun: deque = deque(maxlen=self.OPENINGS)
        self.lock = threading.Lock()               # answers and calls are worded on different threads
        try:
            d = json.loads(path.read_text(encoding="utf-8")) if path else {}
            self.bags = {str(k): [int(i) for i in v] for k, v in d["bags"].items()}
            self.last = {str(k): int(v) for k, v in d["last"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.bags, self.last = {}, {}

    def _choose(self, key: str, ways: list) -> str:
        with self.lock:
            bag = [i for i in self.bags.get(key, []) if i < len(ways)]
            if not bag:
                bag = list(range(len(ways)))
                self.rng.shuffle(bag)
            fine = [i for i in bag if i != self.last.get(key)] or bag
            fresh = [i for i in fine if not opening(ways[i]) or opening(ways[i]) not in self.begun]
            i = (fresh or fine)[-1]
            bag.remove(i)
            self.bags[key], self.last[key] = bag, i
            self.begun.append(opening(ways[i]))
            if self.path is not None:
                try:
                    tmp = self.path.with_suffix(".tmp")
                    tmp.write_text(json.dumps({"bags": self.bags, "last": self.last}), encoding="utf-8")
                    tmp.replace(self.path)
                except OSError:
                    pass
            return ways[i]

    @staticmethod
    def _capitals(text: str) -> str:
        return re.sub(r"(^|[.!?] )([a-z])", lambda x: x[1] + x[2].upper(), text)

    def say(self, key: str, **facts) -> str:
        """One of the bank's ways to say `key`, with its facts filled in."""
        return self._capitals(self._choose(key, BANK[key]).format(**facts))

    def vary(self, text: str) -> str:
        for pat, more in LINES:
            m = pat.fullmatch(text)
            if m is None:
                continue
            way = self._choose(pat.pattern, ["", *more])            # "": as it was
            if not way:
                return text
            # a number word is only capital where the sentence starts with it
            groups = [g if re.match(r"P?\d|[A-Z][A-Z]|[A-Z]\w* ", g) or pat.pattern.startswith(("I'm", "Go")) else g[:1].lower() + g[1:]
                      for g in m.groups()]
            return self._capitals(way.format(*groups))
        return text
