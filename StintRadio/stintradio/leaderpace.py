"""The race leader's typical lap, put together from the game's list of cars, and the driver's corners against it: minimum speed,
about where the braking starts, and the time lost.

The games give another car's lap distance and speed, not its pedals (RaceRoom has nothing else), and StintRadio reads the list of
cars once a second. One reading a second is some 25 m apart in a slow corner and 70 m on a straight, so:
- Between two readings the car's motion is the one curve that has both distances and both speeds (a cubic in time). Its speed
  can dip between the readings, which is how a minimum that fell between two of them is still found.
- Several clean laps are combined: the median over the laps for times and minimum speeds, all laps' readings together for the
  braking point (they fall in different places on each lap).
- The driver's own laps are thinned to one reading a second and measured in exactly the same way, so what the method rounds off
  is rounded off on both sides.
- The braking point is where the braking line (speed squared falls evenly with distance) meets the top speed of the straight.

A reading must fit the one before it (the distance covered against the speeds), else the lap is thrown away: a reset, a jump, a
wrong speed or a stuck clock gives no lap rather than a wrong one. The race leader can be in another class: that is said, and
the driver's own class leader is recorded as well."""
from __future__ import annotations

import math
from bisect import bisect_right
from statistics import median
from typing import Optional

from .leadergap import _corner, _name, class_leader

MIN_LAPS = 3                 # clean laps of the leader before anything is compared
KEEP_LAPS = 8                # the last clean laps kept per car
PHASES = 8                   # each lap of the driver's is thinned from this many starting moments, like as many laps of the leader's
MAX_CARS = 6                # cars recorded at once (the leaders so far)
CLEAN = 1.02                 # a lap more than 2 % off the car's best recorded lap is not a clean one (start, yellow, traffic)
MAX_GAP_S = 2.5              # longer between two readings: the lap has a hole
MIN_DROP = 8.0               # m/s lost into the corner before it has a braking point worth naming
SAME_M, SAME_KMH = 10.0, 2.0  # smaller differences are not told apart
TOP = 3                      # corners named in the facts (the lookup gives them all)


# ---- one lap: [(distance m, speed m/s, time s)], distance strictly increasing ---------------------------------------
def fits(a: tuple, b: tuple) -> bool:
    """Whether the distance between two readings is what their speeds and the time between them make it."""
    dt = b[2] - a[2]
    if not 0 < dt <= MAX_GAP_S or b[0] < a[0]:
        return False
    run = (a[1] + b[1]) / 2 * dt
    return abs((b[0] - a[0]) - run) <= 8.0 * max(1.0, dt * dt) + 0.1 * run


def time_at(lap: list, d: float) -> Optional[float]:
    """The clock when the car was at distance d; None outside the lap."""
    if len(lap) < 2 or not lap[0][0] <= d <= lap[-1][0]:
        return None
    i = min(bisect_right(lap, d, key=lambda p: p[0]), len(lap) - 1)
    (d0, v0, t0), (d1, v1, t1) = lap[i - 1], lap[i]
    h, lo, hi = t1 - t0, 0.0, 1.0

    def at(s: float) -> float:
        return ((1 + 2 * s) * d0 + s * h * v0) * (1 - s) ** 2 + (s * s) * ((3 - 2 * s) * d1 - (1 - s) * h * v1)
    for _ in range(24):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if at(mid) < d else (lo, mid)
    return t0 + h * (lo + hi) / 2


def min_speed(lap: list, lo: float, hi: float) -> Optional[float]:
    """The lowest speed (m/s) between two distances, also between the readings; None when the lap does not cover them."""
    a, b = time_at(lap, lo), time_at(lap, hi)
    if a is None or b is None or b <= a:
        return None
    best = 1e9
    for (d0, v0, t0), (d1, v1, t1) in zip(lap, lap[1:]):
        if t1 < a or t0 > b:
            continue
        h = t1 - t0
        mean = (d1 - d0) / h
        q2, q1 = 3 * (v0 + v1) - 6 * mean, 6 * mean - 4 * v0 - 2 * v1        # speed = v0 + q1 s + q2 s^2, s = 0..1
        s0, s1 = max(0.0, (a - t0) / h), min(1.0, (b - t0) / h)
        at = [s0, s1] + ([-q1 / (2 * q2)] if q2 > 0 and s0 < -q1 / (2 * q2) < s1 else [])
        best = min([best] + [v0 + q1 * s + q2 * s * s for s in at])
    return best if 0 < best < 1e9 else None


def braking_point(laps: list, lo: float, apex: float, slow: float) -> Optional[float]:
    """About where the braking for a corner starts, from all laps' readings between `lo` and the apex; `slow` is the corner's
    minimum speed. None for a corner with little braking, too few readings in the braking zone, or readings that do not line up."""
    pts = [p for lap in laps for p in lap if lo <= p[0] <= apex]
    if len(pts) < 6:
        return None
    top = median(sorted((p[1] for p in pts), reverse=True)[:3])
    drop = top - slow
    if drop < MIN_DROP:
        return None
    peak = max(p[0] for p in pts if p[1] >= top - 0.08 * drop)
    zone = [(p[0], p[1] ** 2) for p in pts if p[0] > peak - 30 and slow + 0.3 * drop <= p[1] <= top - 0.1 * drop]
    if len(zone) < 4:
        return None
    md, mv = sum(d for d, _ in zone) / len(zone), sum(v for _, v in zone) / len(zone)
    spread = sum((d - md) ** 2 for d, _ in zone)
    if spread <= 0:
        return None
    slope = sum((d - md) * (v - mv) for d, v in zone) / spread
    if slope >= 0:
        return None
    off = math.sqrt(sum((v - mv - slope * (d - md)) ** 2 for d, v in zone) / len(zone)) / -slope      # in metres
    at = md + (top * top - mv) / slope
    return at if off <= 20 and lo - 30 <= at < apex else None


def thin(samples: list, phase: float) -> list:
    """A lap of the driver's (laps.Lap samples, some 50 a second) as one reading a second, from `phase` seconds into it. The
    first and last reading stay, so the whole lap is covered."""
    out, due = [], None
    for p in samples:
        if out and (p[0] <= out[-1][0] or p[6] <= out[-1][2]):
            continue
        if due is None or p[6] >= due or p is samples[-1]:
            out.append((p[0], p[1] / 3.6, p[6]))
            due = samples[0][6] + phase if due is None else p[6] + 1.0
    return out


# ---- recording ------------------------------------------------------------------------------------------------------
class CarLaps:
    """One car's clean laps, from readings once a second."""

    def __init__(self, name: str, cls: str):
        self.name, self.cls = name, cls
        self.laps: list = []
        self.cur: Optional[list] = None              # the lap being recorded; None until the car crosses the line

    def add(self, d: float, v: float, t: float, length: float, pits: bool) -> None:
        if not self.cur:
            self.cur = [(d, v, t)]
            self.whole = False                       # joined part way round
            return
        last = self.cur[-1]
        if t == last[2]:                             # the same reading again (a paused game)
            return
        crossed = last[0] - d > length / 2
        p = (d + length if crossed else d, v, t)
        ok = not pits and fits(last, p)
        if ok and p[0] > last[0]:
            self.cur.append(p)
        elif not ok:
            self.whole = False
        if crossed:
            if self.whole and self.cur[0][0] <= 0:
                self.laps = (self.laps + [self.cur])[-KEEP_LAPS:]
            self.cur = [(last[0] - length, last[1], last[2]), (d, v, t)] if ok else [(d, v, t)]
            self.whole = ok and self.cur[0][0] <= 0
        elif not ok:
            self.cur = [(d, v, t)]


class LeaderPace:
    """Records the cars that lead: overall and in the driver's class. Fed with the race snapshot once a second."""

    def __init__(self):
        self.clear()

    def clear(self) -> None:
        self.cars: dict = {}                         # car id -> CarLaps, in the order they came to lead
        self.length, self.clock = 0.0, None

    def update(self, snap) -> None:
        if not snap or snap.get("session", 0) < 10:
            return
        t, length = float(snap.get("clock", snap["t"])), float(snap["track_len"])
        if length < 500:
            return
        if abs(length - self.length) > 1 or (self.clock is not None and t < self.clock - 1):      # another track, a restart
            self.clear()
            self.length = length
        self.clock = t
        for c in leaders(snap):
            if c is not None and not c.get("me"):
                known = self.cars.get(c["id"])
                if known is None or known.name != _name(c):
                    self.cars.pop(c["id"], None)
                    self.cars[c["id"]] = CarLaps(_name(c), str(c.get("cls", "")).strip())
        lead = {c["id"] for c in leaders(snap) if c is not None}
        for i in [k for k in self.cars if k not in lead][:max(0, len(self.cars) - MAX_CARS)]:
            del self.cars[i]
        for c in snap["cars"]:
            rec = self.cars.get(c["id"])
            if rec is not None and c.get("speed") is not None:
                rec.add(float(c["dist"]), float(c["speed"]), t, length, bool(c.get("in_pits")))

    def clean(self, car_id) -> list:
        """The car's clean laps so far, each covering the whole lap."""
        rec = self.cars.get(car_id)
        laps = [(time_at(lap, self.length) - time_at(lap, 0.0), lap) for lap in list(rec.laps)] if rec else []
        best = min((t for t, _ in laps), default=0.0)
        return [(t, lap) for t, lap in laps if t <= best * CLEAN]


def leaders(snap) -> tuple[Optional[dict], Optional[dict]]:
    """(the car leading the race, the car leading the driver's class); either can be None or the driver."""
    first = next((c for c in snap["cars"] if c.get("place") == 1), None)
    return first, class_leader(snap)[1]


# ---- the comparison -------------------------------------------------------------------------------------------------
def compare(lead: list, mine: list, corners: list, length: float) -> list:
    """[{corner, loss, mine_kmh, lead_kmh, brake (m, + = the driver brakes later)}], most time lost first. Laps as above. A corner
    counts from its entry to the next corner's entry, the last one to the line, as in leadergap."""
    cs, out = sorted(corners, key=lambda c: c.apex), []
    for i, c in enumerate(cs):
        end = cs[i + 1].entry if i + 1 < len(cs) else length - 10
        before = (cs[i - 1].apex + c.apex) / 2 if i else 0.0
        after = (c.apex + cs[i + 1].apex) / 2 if i + 1 < len(cs) else length - 10
        got = []
        for laps in (mine, lead):
            took = [b - a for a, b in ((time_at(l, max(c.entry, 10.0)), time_at(l, end)) for l in laps)
                    if a is not None and b is not None and b > a]
            slow = [v for v in (min_speed(l, max(before, c.apex - 60, 10.0), min(after, c.apex + 60)) for l in laps) if v]
            if not took or not slow:
                break
            slow = median(slow)
            got.append((median(took), slow, braking_point(laps, c.lo, c.apex, slow)))
        if len(got) < 2 or end - c.entry < 20:
            continue
        (tm, vm, bm), (tl, vl, bl) = got
        out.append({"corner": c, "loss": tm - tl, "mine_kmh": vm * 3.6, "lead_kmh": vl * 3.6,
                    "brake": bm - bl if bm is not None and bl is not None else None})
    return sorted(out, key=lambda r: -r["loss"])


def _line(r: dict) -> str:
    diff, b = r["mine_kmh"] - r["lead_kmh"], r["brake"]
    speed = f"minimum speed about {r['mine_kmh']:.0f} km/h against {r['lead_kmh']:.0f}" + (" (the same)" if abs(diff) < SAME_KMH else "")
    brake = ("no braking point to compare" if b is None else "brakes at about the same place" if abs(b) < SAME_M
             else f"the driver brakes about {5 * round(abs(b) / 5)} m {'later' if b > 0 else 'earlier'}")
    return f"{_corner(r['corner'])}: {abs(r['loss']):.2f} s {'lost' if r['loss'] >= 0 else 'gained'}, {speed}, {brake}"


def _clock(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def driver_laps(svc, length: float) -> list:
    """The driver's clean laps of this session (the last few), as (time, samples)."""
    laps = [l for l in list((getattr(svc, "recent_laps", None) or {}).values())
            if l is not None and not l.normalized and len(l.samples) > 100 and abs(l.samples[-1][0] - length) < 100]
    best = min((l.time for l in laps), default=0.0)
    return [(l.time, l.samples) for l in laps if l.time <= best * CLEAN]


def report(svc, top: int = TOP) -> str:
    """The LEADER'S CORNERS block: against the race leader, and the class leader when that is another car. '' outside a race or
    when the driver leads."""
    book, snap = getattr(svc, "leader_pace", None), getattr(svc, "snap", None)
    if book is None or not snap or snap.get("session", 0) < 10:
        return ""
    first, own = leaders(snap)
    me = snap["me"]
    if first is None or first.get("me"):
        return ""
    corners = list(getattr(getattr(svc, "coach", None), "corners", None) or [])
    own_laps = driver_laps(svc, book.length)
    mine = [thin(s, k / PHASES) for _, s in own_laps for k in range(PHASES)]
    out = [f"LEADER'S CORNERS (approximate: the leader's position and speed are read once a second and at least {MIN_LAPS} clean laps "
           "are combined; the driver's laps are measured the same way; time is from each corner's entry to the next):"]
    for role, c in (("Race leader", first), ("Class leader", own)):
        if c is None or c.get("me") or (role == "Class leader" and c["id"] == first["id"]):
            continue
        cls, my_cls = str(c.get("cls", "")).strip(), str(me.get("cls", "")).strip()
        who = f"{role} {_name(c)}, class {cls or 'unknown'}"
        if role == "Race leader" and cls.lower() != my_cls.lower():
            who += f" (not the driver's class, {my_cls or 'unknown'}: part of the difference is the car)"
        if c.get("speed") is None:
            out.append(f"{who}: this game gives no speed for other cars.")
            continue
        laps = book.clean(c["id"])
        if len(laps) < MIN_LAPS:
            out.append(f"{who}: only {len(laps)} of the {MIN_LAPS} clean laps needed are recorded, so no comparison yet.")
            continue
        if not mine or not corners:
            out.append(f"{who}: recorded, but the driver has no clean lap this session to compare yet.")
            continue
        rows = compare([l for _, l in laps], mine, corners, book.length)
        if not rows:
            out.append(f"{who}: no corner could be compared.")
            continue
        lost, gained = [r for r in rows if r["loss"] > 0.02], [r for r in rows if r["loss"] < -0.02]
        out.append(f"{who}: typical lap {_clock(median(t for t, _ in laps))} from {len(laps)} clean laps, the driver's "
                   f"{_clock(median(t for t, _ in own_laps))} from {len(own_laps)}. "
                   + ("Most time lost: " + "; ".join(_line(r) for r in lost[:top]) + "." if lost else "No corner loses time."))
        if gained:
            out.append("Most gained: " + "; ".join(_line(r) for r in gained[::-1][:1 if top <= TOP else top]) + ".")
        level = [r for r in rows if abs(r["loss"]) <= 0.02]
        if level and top > TOP:
            out.append("Level: " + "; ".join(_line(r) for r in level) + ".")
    return " ".join(out)


def lookup(svc) -> str:
    """The `leader_corners` lookup: every corner."""
    return report(svc, top=99) or "Nothing to compare: this is not a race, or the driver leads it."
