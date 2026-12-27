"""What the driver has been told to work on in each corner, and what came of it.

A real engineer says a thing once, watches the next laps, and then says what changed: sorted, better, or still there. A fixed
corner is not mentioned again unless the problem comes back; one that does not change is said twice at most and then left alone.
The notes are kept per track and car for a few hours, so a new session or a restart does not start the same talk again."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from driverdirector.phrasing import w as words

FOLLOW_LAPS = 3            # laps to work on it before the engineer comes back to it
MAX_TOLD = 2               # a corner is talked about this often, whatever the advice; then it is left alone
MAX_OPEN = 3               # things to work on at a time
CLEAN_LAPS = 3             # this many laps in a row without the problem, and no time lost on the last: fixed (two is chance)
LOSS_S = 0.08              # a corner "lost time" from here
BETTER = 0.7               # the size is down to this part of what it was: better
KEEP_S = 3 * 3600.0        # a break longer than this is another day's driving
MOVED_M = 50.0             # a corner number whose apex moved this far is another corner

WHAT = {"gear_high": "a gear too high", "gear_low": "a gear too low", "short_shift": "revving it out on the exit",
        "brake_early": "braking early", "brake_late": "braking late", "brake_soft": "light on the brakes",
        "apex": "missing the apex", "early_turn": "turning in early", "throttle": "late on the power", "loss": "losing time"}
STILL = ("You're still {what} in {name}, same as when I mentioned it. I'll leave that one with you.",
         "{name} hasn't changed since we talked about it, still {what}. Your call from here.",
         "I said it before about {name}: still {what}. That's the last you'll hear of it from me.",
         "No change in {name} yet, you're {what} there. Have a play with it when you've got room.")
METRES = ("brake_early", "brake_late", "throttle")


def size(kind: str, n) -> Optional[float]:
    """How big the problem was on this lap, in the unit it is talked about; None when that was not measured."""
    v = {"brake_early": -n.brake_diff if n.brake_diff is not None else None, "brake_late": n.brake_diff, "throttle": n.throttle_diff,
         "loss": n.delta}.get(kind)
    return round(float(v), 2) if v is not None else None


def there(kind: str, n) -> bool:
    """Whether the problem showed on this lap: the habit's own test, or the tip the lap's loss would give."""
    from .engineer import CHECKS, TIP_KINDS, _tip
    if kind in CHECKS and CHECKS[kind](n):
        return True
    return n.delta >= LOSS_S and (kind == "loss" or TIP_KINDS.get(_tip(n)) == kind)


class Advice:
    def __init__(self, path: Optional[Path] = None, combo: str = "", now: Callable[[], float] = time.time):
        self.path, self.combo, self.now = path, combo, now
        self.lap = 0                       # laps judged here, over sessions
        self.items: dict = {}              # (corner, kind) -> {name, told, lap, was, size, laps: [bool], state}
        self.apexes: dict = {}
        self.book = None                   # wording.Wording: many ways to say the follow-ups
        self.asked = 0                     # follow-ups made, for the wording of the next
        self.lock = threading.RLock()      # "heard" comes from the speaker's thread
        self._load()

    # ---- keeping it ----------------------------------------------------------------------------------------------
    def _load(self) -> None:
        if self.path is None:
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if d["combo"] != self.combo or not 0 <= self.now() - d["t"] < KEEP_S:
                return
            items = {(int(i["n"]), str(i["kind"])): {k: i[k] for k in ("name", "told", "lap", "was", "size", "laps", "state", "ok", "praised", "back")}
                     for i in d["items"]}
            self.lap, self.items = int(d["lap"]), items
            self.apexes = {int(k): float(v) for k, v in d["apexes"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def save(self) -> None:
        if self.path is None:
            return
        with self.lock:
            d = {"combo": self.combo, "t": self.now(), "lap": self.lap, "apexes": self.apexes,
                 "items": [{"n": n, "kind": k, **i} for (n, k), i in self.items.items()]}
            try:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(d), encoding="utf-8")
                tmp.replace(self.path)
            except OSError:
                pass

    def corners(self, corners) -> None:
        """A (new) reference lap's corner map: what was said about a number that is another corner now is forgotten."""
        new = {c.n: float(c.apex) for c in corners}
        with self.lock:
            gone = {n for n, a in self.apexes.items() if n not in new or abs(new[n] - a) > MOVED_M}
            self.items = {k: i for k, i in self.items.items() if k[0] not in gone}
            self.apexes = new

    # ---- each lap ------------------------------------------------------------------------------------------------
    def lap_done(self, notes: list) -> None:
        with self.lock:
            self.lap += 1
            by_n = {n.n: n for n in notes if n.n}
            for (num, kind), i in self.items.items():
                n = by_n.get(num)
                if n is not None:
                    i["laps"] = (i["laps"] + [there(kind, n)])[-FOLLOW_LAPS:]
                    i["size"], i["ok"] = size(kind, n), n.delta < LOSS_S

    def _told(self, num: int, kind: str, name: str, now_size: Optional[float]) -> None:
        old = self.items.get((num, kind))
        self.items[(num, kind)] = {"name": name, "told": (old["told"] if old else 0) + 1, "lap": self.lap, "was": now_size,
                                   "size": now_size, "laps": [], "state": "open", "ok": False, "praised": bool(old and old["praised"]),
                                   "back": bool(old and old["state"] == "fixed")}

    def heard(self, *told: tuple, fixed: tuple = ()) -> Callable[[], None]:
        """For Msg.said: (corner, kind, name, size) told, and the keys whose "sorted" was said."""
        def done() -> None:
            with self.lock:
                for t in told:
                    self._told(*t)
                for k in fixed:
                    if k in self.items:
                        self.items[k].update(state="fixed", praised=True)
            self.save()
        return done

    def _clean(self, i: dict) -> bool:
        return i["ok"] and len(i["laps"]) >= CLEAN_LAPS and not any(i["laps"][-CLEAN_LAPS:])

    def fixed(self) -> list:
        """Told, and gone for good, not yet said so. Said once for each; a second time it is only noted."""
        with self.lock:
            now = [(k, i) for k, i in self.items.items() if i["state"] in ("open", "left") and self._clean(i)]
            for _, i in now:
                if i["praised"]:
                    i["state"] = "fixed"
            return [k for k, i in now if not i["praised"]]

    def _times(self, num: int) -> int:
        return sum(i["told"] for k, i in self.items.items() if k[0] == num)

    def follow_up(self) -> Optional[tuple]:
        """(what to say, the told entry) about something told a few laps ago that is still there. One a lap, the oldest first; the
        second time without a change it is left with the driver."""
        with self.lock:
            due = [(i["lap"], k, i) for k, i in self.items.items()
                   if i["state"] == "open" and self.lap - i["lap"] >= FOLLOW_LAPS and sum(i["laps"]) >= 2 and i["laps"][-1]]
            for _, (num, kind), i in sorted(due, key=lambda d: d[:2]):
                was, now = i["was"], i["size"]
                better = was is not None and now is not None and was > 0 and now <= was * BETTER
                if self._times(num) >= MAX_TOLD:
                    i["state"] = "left"
                    continue
                self.asked += 1
                return self._say(i, kind, was, now, better, self.asked - 1), (num, kind, i["name"], now)
        return None

    def _say(self, i: dict, kind: str, was, now, better: bool, pick: int = 0) -> str:
        name, what = i["name"], WHAT.get(kind, "losing time")
        if better:
            if kind in METRES:
                a, b = (max(5, int(round(x / 5) * 5)) for x in (was, now))
                if a > b and self.book is not None:
                    return self.book.say("better_metres", c=name, now=words(b), was=words(a))
                if a > b:
                    return f"{name} is better, {words(b)} metres now and it was {words(a)}. Same again."
            if self.book is not None:
                return self.book.say("better", c=name)
            return f"{name} is better than when I brought it up. Keep going that way."
        if self.book is not None:
            return self.book.say("still", c=name, what=what)
        return STILL[pick % len(STILL)].format(name=name, what=what)

    def may_tell(self, num: int, kind: str) -> str:
        """"new", "back" (it was fixed and is there again) or "" (told already, or the corner has something to work on)."""
        with self.lock:
            i = self.items.get((num, kind))
            if i is not None:
                return "back" if i["state"] == "fixed" and not i["back"] and sum(i["laps"]) >= FOLLOW_LAPS else ""
            busy = [k[0] for k, x in self.items.items() if x["state"] == "open"]
            return "" if num in busy or len(busy) >= MAX_OPEN or self._times(num) >= MAX_TOLD else "new"

    def facts(self) -> str:
        """For the engineer's answers: what was told and what came of it."""
        with self.lock:
            say = {"open": "working on it", "fixed": "fixed", "left": "still there, left with the driver"}
            return "; ".join(f"{i['name']}, {WHAT.get(k[1], 'losing time')}: {say[i['state']]}" for k, i in self.items.items())
