"""Race start fuel from qualifying: the litres used on each clean qualifying lap (practice and warm-up laps when there
is no qualifying yet), and from that rate and the race length the fuel to start the race with, plus a safety margin.

Only measured laps count: a lap with the pit lane in it (out-lap, in-lap), a lap where fuel went up or dropped by more
than half the tank, and a slow lap (cool-down, traffic, a spin: over 107 % of the best clean lap) are left out, so the
rate is what a flying lap burns. It is kept per track and car, so it is still there when the race session starts (the
race watcher is new for every session). Nothing is guessed: with no clean lap, or no race length, it says so."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Optional

from driverdirector.phrasing import w as words

from .engineer import Msg

MARGIN_LAPS = 1            # the safety margin: one more lap of fuel than the race needs (as the stint plan keeps)
SLOW = 1.07                # a lap slower than this times the best clean lap is not a flying lap
KEEP = 6                   # clean laps kept per session kind
SOURCES = ("qualifying", "practice", "warm-up")    # the first one with a clean lap gives the rate


@dataclass
class Need:
    litres: int            # to put in at the start, whole litres, rounded up
    laps: int              # race laps the fuel is for (without the margin)
    per_lap: float         # litres a lap
    source: str            # "qualifying", "practice" or "warm-up"
    n: int                 # clean laps the rate is from
    lap_time: Optional[float] = None    # the lap time a timed race was counted with
    cap: float = 0.0       # tank capacity, 0 when unknown
    over_cap: bool = False # more than the tank holds: a stop is needed anyway

    def say(self) -> str:
        if self.over_cap:
            return (f"Start full, {words(int(self.cap))} litres. The race needs about {words(self.litres)}, so you'll "
                    f"need a stop.")
        return (f"Start the race with {words(self.litres)} litres. That's {words(self.laps)} "
                f"{'lap' if self.laps == 1 else 'laps'} at {_say_rate(self.per_lap)} from {self.source}, "
                f"plus a lap in hand.")

    def fact(self) -> str:
        how = f"{self.laps} laps" + (f" (race time over a {self.lap_time:.1f} s lap, rounded up)" if self.lap_time else "")
        tail = (f"; that is more than the {self.cap:.0f} litre tank, so start full and a stop is needed" if self.over_cap
                else "")
        return (f"Start fuel for this race: {self.litres} litres = {how} at {self.per_lap:.2f} litres a lap (from "
                f"{self.n} clean {self.source} laps) plus {MARGIN_LAPS} lap in hand, rounded up{tail}.")


def _say_rate(x: float) -> str:
    whole, tenth = int(x), int(round((x - int(x)) * 10)) % 10
    return f"{words(whole)} point {words(tenth)} litres a lap" if tenth else f"{words(whole)} litres a lap"


def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def start_fuel(per_lap: float, laps: float = 0, minutes: float = 0, lap_time: Optional[float] = None, cap: float = 0.0,
               source: str = "qualifying", n: int = 1) -> Optional[Need]:
    """The fuel to start a race of `laps` laps, or of `minutes` minutes at `lap_time` seconds a lap, with MARGIN_LAPS in
    hand. None when it cannot be worked out (no rate, no race length, no lap time for a timed race)."""
    if not per_lap or per_lap <= 0:
        return None
    if laps and laps > 0:
        race_laps, used_t = math.ceil(laps), None
    elif minutes and minutes > 0 and lap_time and lap_time > 0:
        race_laps, used_t = math.ceil(minutes * 60 / lap_time), lap_time     # the lap running when the clock ends is finished
    else:
        return None
    litres = math.ceil(per_lap * (race_laps + MARGIN_LAPS) - 1e-9)
    over = bool(cap and cap > 0 and litres > cap)
    return Need(litres, race_laps, per_lap, source, n, used_t, float(cap or 0), over)


LAPS_RE = re.compile(r"\b(\d{1,3})\s*-?\s*laps?\b", re.I)
MIN_RE = re.compile(r"\b(\d{1,4})\s*-?\s*(?:minutes?|mins?)\b", re.I)
HOUR_RE = re.compile(r"\b(\d{1,2}(?:\.\d)?)\s*-?\s*(?:hours?|hrs?|h)\b", re.I)
WORDS_N = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10, "twelve": 12,
           "fifteen": 15, "twenty": 20, "twenty-five": 25, "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50,
           "sixty": 60, "ninety": 90}
WORD_RE = re.compile(r"\b(" + "|".join(sorted(WORDS_N, key=len, reverse=True)) + r")\s*-?\s*(laps?|minutes?|mins?|hours?)\b",
                     re.I)
HALF_HOUR = re.compile(r"\bhalf(?:\s+an?)?\s*-?\s*hour\b", re.I)


def race_length(text: str) -> tuple[float, float]:
    """(laps, minutes) said in a question ("a 20 lap race", "the race is 45 minutes", "two hours"); (0, 0) when none."""
    t = text or ""
    m = LAPS_RE.search(t)
    if m and 0 < int(m.group(1)) <= 500:
        return float(m.group(1)), 0.0
    m = MIN_RE.search(t)
    if m and 0 < int(m.group(1)) <= 1440:
        return 0.0, float(m.group(1))
    m = HOUR_RE.search(t)
    if m and 0 < float(m.group(1)) <= 24:
        return 0.0, float(m.group(1)) * 60
    m = WORD_RE.search(t)
    if m:
        n, unit = WORDS_N[m.group(1).lower()], m.group(2).lower()
        return (float(n), 0.0) if unit.startswith("lap") else (0.0, float(n) * (60 if unit.startswith("hour") else 1))
    if HALF_HOUR.search(t):
        return 0.0, 30.0
    return 0.0, 0.0


@dataclass
class QualiFuel:
    """Measures litres per clean lap outside the race and says the start fuel once when the race session begins."""
    key: str = ""                                       # "track|car" the laps belong to
    laps: dict = field(default_factory=dict)            # session kind -> [(litres, seconds)]
    cap: float = 0.0
    _lap: Optional[int] = None
    _lap_t: float = 0.0
    _lap_fuel: Optional[float] = None
    _pitted: bool = False
    _kind: str = ""
    _said: str = ""                                     # the key of the race the start fuel was said for

    def rate(self) -> Optional[tuple[float, str, int, float]]:
        """(litres a lap, source kind, clean laps, best clean lap time) or None before any clean lap."""
        for kind in SOURCES:
            got = self.laps.get(kind) or []
            if got:
                best = min(t for _, t in got)
                fast = [(u, t) for u, t in got if t <= best * SLOW]
                return sum(u for u, _ in fast) / len(fast), kind, len(fast), best
        return None

    def need(self, laps: float = 0, minutes: float = 0) -> Optional[Need]:
        r = self.rate()
        if r is None:
            return None
        return start_fuel(r[0], laps, minutes, r[3], self.cap, r[1], r[2])

    def update(self, snap: Optional[dict], kind: str, track: str, car: str, race: Optional[dict] = None) -> list[Msg]:
        """One snapshot (about once a second). `kind` is the session kind ("qualifying", "race" ...); `race` is
        {"laps": n, "minutes": m} for the session being run. Never raises: fuel advice must not stop the engineer."""
        try:
            return self._update(snap, kind, track, car, race or {})
        except (KeyError, TypeError, ValueError, ZeroDivisionError, AttributeError):
            return []

    def _update(self, snap, kind: str, track: str, car: str, race: dict) -> list[Msg]:
        if not snap:
            return []
        key = f"{track}|{car}"
        if key != self.key:                                       # another track or car: nothing measured applies
            self.key, self.laps, self.cap, self._lap, self._said = key, {}, 0.0, None, ""
        if kind != self._kind:                                    # a new session: the lap count starts again
            self._kind, self._lap = kind, None
        me = snap["me"]
        cap = _num(snap.get("fuel_cap"))
        if cap and cap > 0:
            self.cap = cap
        if kind == "race":
            return self._race_start(snap, me, race)
        if kind not in SOURCES:
            return []
        lap, fuel, t = snap.get("lap"), _num(snap.get("fuel")), _num(snap.get("t"))
        if not isinstance(lap, int) or fuel is None or fuel < 0 or t is None:
            return []
        if self._lap is None:
            self._lap, self._lap_t, self._lap_fuel, self._pitted = lap, t, fuel, bool(me["in_pits"])
            return []
        if me["in_pits"]:
            self._pitted = True
        if lap == self._lap:
            return []
        used, secs = (self._lap_fuel - fuel) if self._lap_fuel is not None else 0.0, t - self._lap_t
        if lap == self._lap + 1 and not self._pitted and 0 < used < (self.cap / 2 if self.cap else 1e9) and 10 < secs < 3600:
            got = self.laps.setdefault(kind, [])
            got.append((used, secs))
            del got[:-KEEP]
        self._lap, self._lap_t, self._lap_fuel, self._pitted = lap, t, fuel, bool(me["in_pits"])
        return []

    def _race_start(self, snap: dict, me: dict, race: dict) -> list[Msg]:
        """Once per race, before the first lap is done: the fuel to start with, from the measured rate."""
        if (_num(me.get("laps")) or 0) > 0:
            return []
        laps, minutes = _num(race.get("laps")) or 0, _num(race.get("minutes")) or 0
        tag = f"{self.key}|{laps}|{minutes}"
        if tag == self._said:
            return []
        n = self.need(laps, minutes)
        if n is None:
            return []
        self._said = tag
        text = n.say()
        fuel = _num(snap.get("fuel"))
        if fuel is not None and fuel >= 0 and not n.over_cap:
            if fuel < n.litres - 0.5:
                text += f" You have {words(int(fuel))} in, that's {words(math.ceil(n.litres - fuel))} short."
            elif fuel > n.litres + n.per_lap * 2:
                text += f" You have {words(int(fuel))} in, more than you need."
        return [Msg(text, priority=1, expires=60, kind="fuel")]

    def facts(self, race: Optional[dict] = None) -> str:
        """The START FUEL line for the engineer's facts: the measured rate, the margin rule and, when the race length
        is known, the answer."""
        r = self.rate()
        if r is None:
            return ""
        per, src, n, best = r
        out = [f"START FUEL (for the race start): {src} fuel use {per:.2f} litres a lap over {n} clean laps, best clean lap "
               f"{best:.1f} s. Rule: race laps (a timed race: minutes x 60 / {best:.1f} s, rounded up) plus {MARGIN_LAPS} "
               f"lap in hand, times the rate, rounded up to whole litres"
               + (f"; tank {self.cap:.0f} litres." if self.cap else ".")]
        race = race or {}
        need = self.need(race.get("laps") or 0, race.get("minutes") or 0)
        if need is not None:
            out.append(need.fact())
        return " ".join(out)
