"""Setup changes the driver reports on the radio ("I changed my wing to six"): each is logged with its value and lap, and
after three clean laps the lap time, sectors, top speed on the straights, minimum corner speeds, tyre temperatures and tyre
wear are compared with the clean laps before it (or with the reference lap when there are none), and said on the radio.

Recognised here, without Claude, so it is quick and always the same; a question or a plan ("should I ...", "next stop")
is left to Claude. Nothing is sent to the game and no setup file is read: the value is what the driver said.

A wing, spring or pressure can only be changed in the pits, so such a change counts from the last pit visit, also when the
driver only mentions it some laps later; brake bias, ABS and the like count from the lap they are reported on. Fuel load, fresh
tyres, a wetter track and scattered lap times change the pace too: when they differ, that is said and no verdict is given."""
from __future__ import annotations

import re
import threading
from array import array
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import Optional

from driverdirector.phrasing import w as words

BASE_LAPS = TEST_LAPS = 3
CLEAN_PCT = 1.07           # a lap slower than this times the best clean lap (traffic, a mistake, a safety car) is not used
KEEP_LAPS = 40
SETTLE_TICKS = 3           # readings after the line before the report: the game's sector times come a moment later
CORNER_M = 60.0            # a corner's minimum speed is looked for this far either side of its slowest point
STRAIGHT = 0.85            # a stretch between corners counts as a straight when it reaches this much of the top speed
FASTER, SLOWER = 0.10, 0.15
FUEL_L, WORN_PCT, WET, SPREAD_S = 8.0, 10.0, 0.10, 1.2      # differences that make the comparison doubtful

# ---- what the driver said --------------------------------------------------------------------------------------------
_AXLE = r"(?:(front|rear) )?"
ITEMS = [(name, re.compile(r"\b(?:" + pat + r")\b")) for name, pat in (
    ("wing", _AXLE + r"wings?"), ("splitter", r"(?:front )?splitter"),
    ("anti-roll bar", _AXLE + r"(?:anti ?roll ?bars?|roll ?bars?|sway ?bars?|arbs?)"), ("anti-roll bar", r"(front|rear) bars?"),
    ("ride height", _AXLE + r"ride ?heights?"), ("brake bias", r"brake (?:bias|balance)"), ("brake ducts", _AXLE + r"brake ducts?"),
    ("tyre pressures", _AXLE + r"(?:(?:tyre|tire) )?pressures?"), ("camber", _AXLE + r"camber"), ("toe", _AXLE + r"toe"),
    ("springs", _AXLE + r"springs?"), ("dampers", _AXLE + r"(?:dampers?|bump|rebound)"),
    ("differential", r"(?:diff|differential)(?: preload)?|preload"), ("final drive", r"final drive"),
    ("ABS", r"abs"), ("traction control", r"tc|traction control"), ("engine map", r"engine map"),
    ("engine braking", r"engine brak(?:e|ing)"))]
# changed from the cockpit while driving -> its name in experiments.py ("" when the game does not show it there)
COCKPIT = {"brake bias": "brake_bias", "ABS": "abs", "traction control": "tc", "engine map": "engine_map",
           "engine braking": "engine_brake", "anti-roll bar": ""}

_UNITS = {n: i for i, n in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                     "fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {n: 10 * i for i, n in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_VERB = (r"(?:changed|set|put|moved|adjusted|raised|lowered|increased|decreased|dropped|reduced|added|took|taken|turned|went|gone|"
         r"switched|softened|stiffened)")
_BARE = r"\b(?:changed|adjusted|raised|lowered|increased|decreased|reduced|softened|stiffened)\b"      # enough without a value
TOLD = re.compile(r"(?<![\w'])(?:i|we|i've|we've)(?![\w'])(?: [\w']+){0,2}? " + _VERB + r"\b"
                  r"|^(?:(?:ok|okay|so|hey|hi|just|right|copy|bono) (?:, )?)*(?!set\b|put\b)" + _VERB + r"\b"
                  r"|\b(?:changed|moved|set) (?:up |down )?to (?:minus )?\d"
                  r"|\bnow (?:at |on |to )?(?:minus )?\d|\d(?: \w+)? now\b")
NOT_TOLD = re.compile(r"\b(?:will|want|going|gonna|would|might|could|should|shall|can|need|if|how|what|why|when|which|do|does|"
                      r"did|not|never|about to|you)\b|n't\b|'ll\b|'d\b")
PLANNED = re.compile(r"\bnext (?:stop|pit|time|race|session)\b|\bpit ?menu\b|\b(?:changed|made up) my mind\b")
NUM = r"((?:minus )?\d+(?:\.\d+)?)(?![\d.]*\d)(?! ?(?:tenths?|seconds?|laps?|places?|positions?|metres?|minutes?)\b)"
UNIT = r"(?: ?(psi|percent|%|mm|millimetres?|millimeters?|degrees?))?"
STEPS = re.compile(r"\b(\d+|a couple of|a couple|a few|a) (click|notch|hole|step)(?:es|s)?\b")
TO = re.compile(r"\b(?:to|at|on|is|now) " + NUM + UNIT)
WAYS = (("stiffer", r"stiff\w*"), ("softer", r"soft\w*"), ("forward", r"forwards?|towards the front"),
        ("rearward", r"rearwards?|backwards?|towards the rear"), ("up", r"up|more|higher|raised|increased|added"),
        ("down", r"down|less|lower\w*|reduced|decreased|dropped|took|taken|off"))


def _plain(text: str) -> str:
    """Lower case, spaced out, with the numbers in digits: "Fifty-four point five" -> "54.5"."""
    t = (text or "").lower().replace("\u2019", "'")
    t = re.sub(r"(?<![\w.])-(?=\d)", "minus ", t)
    t = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", t)
    tok = re.findall(r"\d+(?:[.,]\d+)?|[a-z']+|[^\sa-z\d']", t)
    out, i = [], 0
    while i < len(tok):
        a = tok[i]
        if a in _TENS or a in _UNITS:
            n = _TENS.get(a, _UNITS.get(a))
            if a in _TENS and i + 1 < len(tok) and 0 < _UNITS.get(tok[i + 1], 0) < 10:
                i += 1
                n += _UNITS[tok[i]]
            a = str(n)
        if a.isdigit() and i + 2 < len(tok) and tok[i + 1] == "point" and (tok[i + 2].isdigit() or _UNITS.get(tok[i + 2], 99) < 10):
            i += 2
            a += "." + str(_UNITS.get(tok[i], tok[i]))
        out.append(re.sub(r"(?<=\d),(?=\d)", ".", a))
        i += 1
    return " ".join(out)


def say_number(x: str) -> str:
    """"54.5" -> "fifty-four point five"."""
    minus = x.startswith(("-", "minus "))
    whole, _, frac = x.replace("minus ", "").lstrip("-").partition(".")
    return (("minus " if minus else "") + words(int(whole))
            + (" point " + " ".join(words(int(d)) for d in frac) if frac else ""))


@dataclass
class Change:
    item: str                  # "rear wing"
    value: str = ""            # as it is said after the item: "to six", "up two clicks"; "" when the driver gave none
    kind: str = ""             # the ITEMS name
    told: int = 0              # the lap it was reported on
    lap: int = 0               # the lap it counts from: this lap is not judged

    def say(self) -> str:
        return f"{self.item} {self.value}".strip()


def _value(clause: str, after: int = 0) -> str:
    """The value in one part of the sentence; `after`: where the item's name ends ("wing 6")."""
    m = STEPS.search(clause)
    if m:
        n, step = m.groups()
        one = n in ("1", "a")
        count = f"{'one' if one else words(int(n)) if n.isdigit() else n} {step}" + ("" if one else "es" if step == "notch" else "s")
        way = next((w for w, pat in WAYS if re.search(r"\b(?:" + pat + r")\b", clause)), "")
        return f"{way} {count}" if way in ("up", "down") else f"{count} {way}" if way else f"by {count}"
    m = TO.search(clause)
    if m is None and after:
        m = re.match(" " + NUM + UNIT, clause[after:])
    if m is None:
        return ""
    unit = "percent" if m.group(2) == "%" else m.group(2) or ""
    return f"to {say_number(m.group(1))} {unit}".strip()


def parse(text: str) -> list[Change]:
    """The setup changes the driver says were made; [] for anything else (a question, a plan, other talk)."""
    t = _plain(text)
    told = TOLD.search(t)
    if told is None or NOT_TOLD.search(t[:told.end()]) or PLANNED.search(t):
        return []
    now_only = not re.search(_VERB, told.group(0))       # "the wing is now six"
    out: list[Change] = []
    pos = 0
    for clause in re.split(r"([,;?]|\.(?!\d)|\band\b|\bthen\b)", t):
        start, pos = pos, pos + len(clause)
        found = next(((name, m) for name, pat in ITEMS for m in [pat.search(clause)] if m), None)
        if found is None:
            if out and not out[-1].value and re.match(r" ?(?:it|it's|from|to|now|up|down)\b", clause):
                out[-1].value = _value(clause)            # "I changed the wing, it's on six now"
            continue
        name, m = found
        if now_only and name == "tyre pressures":         # "my pressures are now 27" is a reading, not a change
            continue
        value = _value(clause, m.end())
        if not value and not (start < told.end() <= pos and re.search(_BARE, told.group(0))):
            continue
        axle = next((g for g in m.groups() if g), "") or ("rear" if name == "wing" else "")
        item = f"{axle} {name}".strip()
        out = [c for c in out if c.item != item] + [Change(item, value, name)]
    return out


def _said_lap(text: str) -> Optional[int]:
    m = re.search(r"\b(?:on|in|at|after) lap (\d+)\b", _plain(text))
    return int(m.group(1)) if m else None


# ---- one lap's numbers -----------------------------------------------------------------------------------------------
def _sectors(sec, time: float) -> list:
    """[end of S1, end of S2, lap] when they are whole, cumulative and of this very lap."""
    s = list(sec or [])
    return s if len(s) == 3 and 0 < s[0] < s[1] < s[2] and abs(s[2] - time) < 0.3 else []


@dataclass
class Rec:
    lap: int
    time: float
    d: array                   # lap distance, speed and time, without the other channels: 40 laps fit in a few MB
    v: array
    t: array
    sectors: list
    source: str = "live"
    temps: Optional[list] = None
    wear: Optional[float] = None       # percent used up on this lap (average of the four)
    worn: Optional[float] = None       # percent worn at its start
    fuel: Optional[float] = None
    wet: Optional[float] = None

    @staticmethod
    def of(lap_no: int, lap) -> "Rec":
        d, v, t, far = array("f"), array("f"), array("f"), -1.0
        for p in lap.samples:
            if p[0] >= far:                               # never backwards, so it can be searched
                far = p[0]
                d.append(p[0])
                v.append(p[1])
                t.append(p[6])
        return Rec(lap_no, lap.time, d, v, t, _sectors(lap.sectors, lap.time), getattr(lap, "source", "live"))

    def between(self, lo: float, hi: float) -> array:
        return self.v[bisect_left(self.d, lo):bisect_right(self.d, hi)]


def _mean(vals) -> Optional[float]:
    vals = [x for x in vals if x is not None]
    return sum(vals) / len(vals) if vals else None


def _split(rec: Rec, like: Optional[Rec]) -> Optional[list]:
    """A lap's three sector times; where it has none of its own (a stored reference), the time it took to the places where
    the sectors ended on `like`."""
    s = rec.sectors
    if not s and like is not None and like.sectors and rec.d and like.d:
        s = []
        for end in like.sectors[:2]:
            i = min(bisect_left(like.t, end), len(like.d) - 1)
            s.append(rec.t[min(bisect_left(rec.d, like.d[i]), len(rec.t) - 1)])
        s.append(rec.time)
    return [s[0], s[1] - s[0], s[2] - s[1]] if s else None


def compare(before: list, after: list, corners: list) -> dict:
    """After against before, as averages. `corners`: (number, slowest point in metres) of the reference lap's corner map.
    A part that was not measured on both sides is left out (None or [])."""
    def diff(f) -> Optional[float]:
        a, b = _mean(map(f, after)), _mean(map(f, before))
        return None if a is None or b is None else a - b

    def both(lo: float, hi: float, pick) -> tuple:
        side = lambda recs: _mean(pick(x) if len(x) else None for x in (r.between(lo, hi) for r in recs))
        return side(before), side(after)

    out = {"time": _mean(r.time for r in after), "d_time": diff(lambda r: r.time), "n_before": len(before), "n_after": len(after),
           "sectors": [], "corners": [], "straights": [], "top": _mean(max(r.v) for r in after if len(r.v))}
    like = next((r for r in after if r.sectors), None)
    sb, sa = [_split(r, like) for r in before], [_split(r, like) for r in after]
    if sb and sa and all(sb) and all(sa):
        out["sectors"] = [_mean(s[k] for s in sa) - _mean(s[k] for s in sb) for k in range(3)]
    for n, apex in corners:
        b, a = both(apex - CORNER_M, apex + CORNER_M, min)
        if a is not None and b is not None:
            out["corners"].append((n, b, a))
    top = max((max(r.v) for r in before if len(r.v)), default=0.0)
    ends = [0.0] + [a for _, a in corners] + [1e9]
    for i, (lo, hi) in enumerate(zip(ends, ends[1:])):
        b, a = both(lo, hi, max)
        if a is not None and b is not None and b >= STRAIGHT * top:
            out["straights"].append((corners[i - 1][0] if i else 0, b, a))
    four = lambda recs: [_mean(r.temps[k] for r in recs if r.temps) for k in range(4)] if any(r.temps for r in recs) else None
    ta, tb = four(after), four(before)
    out["temps"], out["d_temps"] = ta, [a - b for a, b in zip(ta, tb)] if ta and tb else None
    out["wear"], out["wear_before"] = _mean(r.wear for r in after), _mean(r.wear for r in before)
    out["d_fuel"], out["d_worn"], out["d_wet"] = diff(lambda r: r.fuel), diff(lambda r: r.worn), diff(lambda r: r.wet)
    out["spread"] = max((max(r.time for r in g) - min(r.time for r in g) for g in (before, after) if g), default=0.0)
    return out


def doubts(r: dict) -> list:
    """What else was different, so the change alone does not explain the times."""
    out = []
    if r["d_fuel"] is not None and abs(r["d_fuel"]) >= FUEL_L:
        out.append(f"you had about {words(round(abs(r['d_fuel'])))} litres {'more' if r['d_fuel'] > 0 else 'less'} fuel on board")
    if r["d_worn"] is not None and abs(r["d_worn"]) >= WORN_PCT:
        out.append(f"the tyres were {'more worn' if r['d_worn'] > 0 else 'fresher'}")
    if r["d_wet"] is not None and abs(r["d_wet"]) >= WET:
        out.append(f"the track was {'wetter' if r['d_wet'] > 0 else 'drier'}")
    if r["spread"] > SPREAD_S:
        out.append("the lap times were scattered")
    return out


# ---- the words -------------------------------------------------------------------------------------------------------
def _time(d: float) -> str:
    from .engineer import say_delta
    return "level" if abs(d) < 0.05 else f"{say_delta(d)} {'quicker' if d < 0 else 'slower'}"


def _speed(d: float) -> str:
    n = round(abs(d))
    return "about the same" if n < 1 else f"{'up' if d > 0 else 'down'} {words(n)}"


def _start(text: str) -> str:
    return text[:1].upper() + text[1:]


def report(what: str, r: dict, against: str) -> list[str]:
    """The result as two to four short calls, each short enough for a straight and clear on its own. `against`: "laps" (the
    clean laps before), a lap's name ("your reference lap"), or "" (nothing to compare with)."""
    from .engineer import say_laptime
    lap = f"{words(r['n_after'])} clean laps averaging {say_laptime(r['time'])}"
    if not against:
        out = [f"{what}, {lap}. I have nothing from before the change to compare with."]
    else:
        than = "with" if abs(r["d_time"]) < 0.05 else "than"
        out = [f"{what}, {lap}. That's {_time(r['d_time'])} {than} {'before the change' if against == 'laps' else against}."]
        if r["sectors"]:
            out.append("Setup check, " + ", ".join(f"sector {words(k + 1)} {_time(d)}" for k, d in enumerate(r["sectors"])) + ".")
    speeds = []
    if against and r["straights"]:
        speeds.append(f"speed on the straights {_speed(_mean(a - b for _, b, a in r['straights']))}")
    elif r["top"]:
        speeds.append(f"top speed {words(round(r['top']))}")
    if against and r["corners"]:
        n, big = max(((n, a - b) for n, b, a in r["corners"]), key=lambda x: abs(x[1]))
        speeds.append(f"minimum corner speeds {_speed(_mean(a - b for _, b, a in r['corners']))} on average"
                      + (f", most in turn {words(n)}, {_speed(big)}" if abs(big) >= 2 else ""))
    if speeds:
        out.append("With that setup, in kilometres an hour, " + ", ".join(speeds) + ".")
    tyres = []
    if r["temps"]:
        avg = _mean(r["d_temps"]) if r["d_temps"] and against else None
        tyres.append(f"tyres averaging {words(round(_mean(r['temps'])))} degrees" + (
            "" if avg is None else ", no change" if abs(avg) < 1 else f", {words(round(abs(avg)))} {'hotter' if avg > 0 else 'cooler'}"))
    if r["wear"] is not None:
        tyres.append(f"wear {say_number('%.1f' % r['wear'])} percent a lap"
                     + (f", it was {say_number('%.1f' % r['wear_before'])}" if r["wear_before"] is not None and against else ""))
    end = ""
    if against == "laps":
        doubt = doubts(r)
        end = (f"But {' and '.join(doubt[:2])}, so don't read too much into it." if doubt else
               "Quicker, so I'd keep it." if r["d_time"] <= -FASTER else "Slower, so I'd go back." if r["d_time"] >= SLOWER else
               "No real difference on time, so go on feel.")
    if tyres or end:
        out.append(" ".join(([_start(", ".join(tyres)) + "."] if tyres else []) + ([end] if end else [])))
    return [_start(x) for x in out]


# ---- the log ---------------------------------------------------------------------------------------------------------
class SetupLog:
    """Kept on the service. `heard` is called from the radio's thread, the rest from the live loop."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.log: list[Change] = []                       # every change reported, oldest first
        self.last_result = ""
        self.last_detail = ""
        self.pending: Optional[dict] = None               # {"changes", "base", "since"}: what is being compared now
        self._clear()

    def _clear(self) -> None:
        self.laps: dict[int, Rec] = {}
        self.live: dict[int, dict] = {}                   # lap -> running sums of the once-a-second readings
        self.ref: Optional[Rec] = None                    # the reference as it was before any clean lap of this session
        self.now_lap = 0
        self.pit_lap: Optional[int] = None                # the last lap that touched the pit lane
        self.floor = 0                                    # laps up to here had an older setup: not a baseline
        self._ticks = 0

    def new_session(self) -> None:
        """The lap numbers start again. A change not judged yet is kept (made in the garage between sessions), but the laps
        before it are gone, so it is compared with the reference lap."""
        with self.lock:
            self._clear()
            if self.pending:
                self.pending.update(base=0, since=0)

    def new_car(self) -> None:
        """Another car or track: nothing carries over."""
        with self.lock:
            self._clear()
            self.pending, self.log, self.last_result, self.last_detail = None, [], "", ""

    # ---- the driver says so
    def heard(self, text: str) -> tuple[list[Change], str]:
        """(the changes in what the driver said, the answer); ([], "") when it is about something else."""
        new = parse(text)
        if not new:
            return [], ""
        with self.lock:
            named = _said_lap(text)
            for c in new:
                c.told = c.lap = self.now_lap
                if named is not None and named <= self.now_lap:
                    c.lap = named
                elif c.kind not in COCKPIT and self.pit_lap is not None:
                    c.lap = self.pit_lap
            old = self.pending["changes"] if self.pending else []
            fresh = [c for c in new if not any(c.item == o.item and c.value == o.value for o in old)]
            what = " and ".join(c.say() for c in new)
            if not fresh:
                return new, f"Copy, I already have {what}. {_start(self._left())} and I'll report."
            self.log = (self.log + fresh)[-12:]
            base, since = min(c.lap for c in fresh), max(c.lap for c in fresh)
            if self.pending:                               # one more before the first was judged: compared together
                base, since = min(base, self.pending["base"]), max(since, self.pending["since"])
            keep = [o for o in old if not any(o.item == c.item for c in fresh)]
            self.pending = {"changes": keep + fresh, "base": base, "since": since}
            lap = fresh[-1].lap
            return new, f"Copy, {what}, logged{f' on lap {words(lap)}' if lap > 0 else ''}. {_start(self._left())} and I'll compare."

    def _left(self) -> str:
        n = TEST_LAPS - len(self._after())
        return f"{words(n)} clean lap{'' if n == 1 else 's'}" if n > 0 else "give me a moment"

    # ---- the live loop
    def lap_done(self, lap_no: int, lap, ref=None) -> None:
        """A clean lap (whole, valid, not through the pit lane). `ref`: the reference before this lap."""
        with self.lock:
            self._note_ref(ref)
            self._ticks = 0
            if lap_no <= 1:                                # a standing start or an out-lap
                return
            r, x = Rec.of(lap_no, lap), self.live.get(lap_no)
            if x:
                r.temps = [v / x["n"] for v in x["temps"]] if x["n"] else None
                if x["worn0"] is not None and x["worn1"] >= x["worn0"]:
                    r.worn, r.wear = x["worn0"], x["worn1"] - x["worn0"]
                r.fuel, r.wet = x["fuel"], x["wet"]
            self.laps[lap_no] = r
            for old in sorted(self.laps)[:-KEEP_LAPS]:
                del self.laps[old]

    def _note_ref(self, ref) -> None:
        if self.ref is None and not self.laps and ref is not None and ref.samples:
            self.ref = Rec.of(0, ref)

    def tick(self, lap_no: int, snap: dict, worn: Optional[list], corners: list, ref=None) -> list[str]:
        """Once a second on track; returns the calls to make when a comparison is ready."""
        from .tyrewindow import _four
        with self.lock:
            self._note_ref(ref)
            self.now_lap = lap_no
            if snap["me"].get("in_pits"):
                self.pit_lap = lap_no
            x = self.live.get(lap_no)
            if x is None:
                x = self.live[lap_no] = {"n": 0, "temps": [0.0] * 4, "worn0": None, "worn1": None, "fuel": None, "wet": None}
                for old in sorted(self.live)[:-4]:
                    del self.live[old]
            temps = _four((snap.get("car") or {}).get("tyre_c")) or _four(snap.get("tyre_tread_c"))
            if temps:
                x["n"] += 1
                x["temps"] = [a + b for a, b in zip(x["temps"], temps)]
            if worn:
                x["worn1"] = sum(worn) / len(worn)
                x["worn0"] = x["worn1"] if x["worn0"] is None else x["worn0"]
            if x["fuel"] is None and (snap.get("fuel") or 0) > 0:
                x["fuel"] = snap["fuel"]
            if x["wet"] is None:
                x["wet"] = snap.get("wetness")
            self._ticks += 1
            newest = self.laps[max(self.laps)] if self.laps else None
            if newest is not None and not newest.sectors:                 # LMU gives them with the scoring, after the line
                newest.sectors = _sectors(snap["me"].get("sec_last"), newest.time)
            if self.pending is None or self._ticks < SETTLE_TICKS or len(self._after()) < TEST_LAPS:
                return []
            return self._judge(corners)

    def _clean(self) -> list[Rec]:
        best = min((r.time for r in self.laps.values()), default=0.0)
        return [self.laps[k] for k in sorted(self.laps) if self.laps[k].time <= best * CLEAN_PCT]

    def _after(self) -> list[Rec]:
        return [r for r in self._clean() if self.pending and r.lap > self.pending["since"]][:TEST_LAPS]

    def _judge(self, corners: list) -> list[str]:
        p, after = self.pending, self._after()
        before = [r for r in self._clean() if self.floor < r.lap < p["base"]][-BASE_LAPS:]
        against = "laps"
        if not before:
            before = [self.ref] if self.ref is not None else []
            against = "" if not before else "the leader's lap" if self.ref.source == "leader" else "your reference lap"
        self.pending, self.floor = None, p["since"]        # first, so a fault below is not met again every second
        what = " and ".join(c.say() for c in p["changes"])
        r = compare(before, after, corners)
        said = report(what, r, against)
        self.last_result = f"{what}: " + " ".join(said)
        side = lambda rows, name: ", ".join(f"{name(n)} {b:.0f} to {a:.0f}" for n, b, a in rows)
        self.last_detail = ""
        if r["corners"]:
            self.last_detail += f" Minimum speeds before to after, km/h: {side(r['corners'], lambda n: f'turn {n}')}."
        if r["straights"]:
            self.last_detail += f" Top speeds: {side(r['straights'], lambda n: f'after turn {n}' if n else 'after the line')}."
        return said

    # ---- for the engineer and the page
    def view(self) -> str:
        with self.lock:
            if self.pending:
                what = " and ".join(c.say() for c in self.pending["changes"])
                return f"Testing {what}: {len(self._after())} of {TEST_LAPS} clean laps"
            return self.last_result

    def facts(self) -> str:
        with self.lock:
            if not self.log and self.now_lap == 0:         # not on track yet and nothing reported: "no live data" stands
                return ""
            out = ["SETUP CHANGES (reported by the driver on the radio): "
                   + ("; ".join(f"{c.say()} from lap {c.lap}" for c in self.log[-6:]) if self.log else "none yet") + "."]
            if self.pending:
                out.append(self.view() + ", then the program reports the comparison by itself.")
            if self.last_result:
                out.append(f"Last comparison, {self.last_result}{self.last_detail}")
            out.append("The driver logs a change by saying it with its value, e.g. 'I changed my rear wing to six'; the program "
                       "logs and compares it, so that need not be built.")
            return " ".join(out)
