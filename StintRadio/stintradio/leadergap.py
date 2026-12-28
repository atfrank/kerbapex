"""Where the driver loses time to the class leader, so the engineer can answer "which sectors and corners am I losing
to the leader?" on the radio.

Two sources, each used only when it is there:
- Sectors, from the game's own timing: the snapshot's cars carry their cumulative sector times ("sec_best" for their
  best lap, "sec_last" for their last lap: [end of S1, end of S2, whole lap], seconds; -1 or 0 = none). The driver's
  sectors are set against the class leader's, best lap with best lap and last lap with last lap.
- Corners, from telemetry: the class leader's lap recorded by the service (LMU in a race with reference = leader,
  `svc.leader_laps`) against the driver's fastest lap of this session (`svc.recent_laps`). Each corner is timed from its
  entry (just before the braking point) to the next corner's entry, so the run out of a corner counts with it and the
  corners add up to the lap from the first corner's entry.
Nothing is guessed: with no sector times there are no sectors, and with no recorded leader lap there are no corners."""
from __future__ import annotations

from bisect import bisect_left
from typing import Optional

TOP_CORNERS = 3             # corners named in the facts (the lookup lists them all)


def split(cum) -> Optional[list]:
    """[end of S1, end of S2, lap] (cumulative seconds) -> [S1, S2, S3], or None when any is missing or nonsense."""
    try:
        c = [float(x) for x in cum]
    except (TypeError, ValueError):
        return None
    if len(c) != 3 or not (0 < c[0] < c[1] < c[2] < 3600) or c[2] < 10:
        return None
    return [round(c[0], 3), round(c[1] - c[0], 3), round(c[2] - c[1], 3)]


def _name(c: dict) -> str:
    return str(c.get("name", "")).split("#")[0].strip() or f"car {c.get('id', '?')}"


def class_leader(snap) -> tuple[Optional[dict], Optional[dict]]:
    """(the driver's car, the car leading the driver's class) from the snapshot; either can be None."""
    if not snap or not snap.get("cars"):
        return None, None
    cars = [c for c in snap["cars"] if isinstance(c, dict)]
    me = next((c for c in cars if c.get("me")), None)
    if me is None:
        return None, None
    cls = str(me.get("cls", "")).strip().lower()
    place = lambda c: c.get("place") if isinstance(c.get("place"), int) and c.get("place") > 0 else 999
    same = sorted((c for c in cars if str(c.get("cls", "")).strip().lower() == cls), key=place)
    return me, (same[0] if same else None)


def sector_gaps(snap) -> dict:
    """{"leader": name, "lead": bool (the driver leads), "best": [loss S1..S3] or None, "last": ... }: seconds the driver
    is slower than the class leader in each sector (negative = quicker). {} without a snapshot."""
    me, lead = class_leader(snap)
    if me is None or lead is None:
        return {}
    out = {"leader": _name(lead), "lead": lead is me or bool(lead.get("me"))}
    if out["lead"]:
        return out
    for k in ("best", "last"):
        a, b = split(me.get("sec_" + k)), split(lead.get("sec_" + k))
        out[k] = [round(x - y, 3) for x, y in zip(a, b)] if a and b else None
    return out


def time_at(samples: list, d: float) -> Optional[float]:
    """The lap's elapsed time (sample[6]) at lap distance d (sample[0], metres), interpolated; None off the lap."""
    pts, last = [], -1e9
    for p in samples:
        if p[0] > last:                        # keep distance strictly increasing (a reset or a stand-still repeats it)
            pts.append((p[0], p[6]))
            last = p[0]
    if len(pts) < 2 or d < pts[0][0] or d > pts[-1][0]:
        return None
    ds = [p[0] for p in pts]
    i = bisect_left(ds, d)
    if ds[i] == d:
        return pts[i][1]
    (d0, t0), (d1, t1) = pts[i - 1], pts[i]
    return t0 + (t1 - t0) * (d - d0) / (d1 - d0)


def corner_gaps(mine, lead, corners: list) -> list:
    """[(corner, loss)] for each corner, worst first: seconds the driver's lap took more than the leader's from the
    corner's entry to the next corner's entry (the last one to the end of the lap). Corners either lap does not cover
    are left out."""
    if mine is None or lead is None or not corners or not mine.samples or not lead.samples:
        return []
    cs = sorted(corners, key=lambda c: c.entry)
    end = min(mine.samples[-1][0], lead.samples[-1][0])
    out = []
    for i, c in enumerate(cs):
        hi = cs[i + 1].entry if i + 1 < len(cs) else end
        hi = min(hi, end)
        if hi - c.entry < 20:
            continue
        t = [time_at(lap.samples, d) for lap in (mine, lead) for d in (c.entry, hi)]
        if None in t or t[1] <= t[0] or t[3] <= t[2]:
            continue
        out.append((c, round((t[1] - t[0]) - (t[3] - t[2]), 3)))
    return sorted(out, key=lambda x: -x[1])


def laps_to_compare(svc):
    """(the driver's fastest lap this session, the leader's fastest recorded lap on this track), either None."""
    from . import laps as LP
    s = getattr(svc, "sample", None)
    recent = [l for l in (getattr(svc, "recent_laps", {}) or {}).values() if l is not None and not l.normalized]
    mine = min(recent, key=lambda l: l.time) if recent else None
    leads = [l for l in (getattr(svc, "leader_laps", []) or [])
             if not l.normalized and (s is None or LP.key(l.track) == LP.key(s.track))]
    return mine, (min(leads, key=lambda l: l.time) if leads else None)


def _corner(c) -> str:
    name = str(getattr(c, "name", "") or "")
    return f"turn {c.n}" + (f" ({name})" if name and not name.lower().startswith("corner") else "")


def _secs(loss: list) -> str:
    return ", ".join(f"S{i + 1} {abs(x):.2f} s {'slower' if x > 0 else 'quicker'}" if abs(x) >= 0.005 else f"S{i + 1} level"
                     for i, x in enumerate(loss))


def _worst(loss: list) -> str:
    k = max(range(3), key=lambda i: loss[i])
    return f"S{k + 1}" if loss[k] > 0 else ""


def report(svc, top: int = TOP_CORNERS) -> str:
    """The LEADER COMPARISON block ('' when there is nothing to compare at all)."""
    snap = getattr(svc, "snap", None)
    g = sector_gaps(snap)
    mine, lead = laps_to_compare(svc)
    coach = getattr(svc, "coach", None)
    cg = corner_gaps(mine, lead, getattr(coach, "corners", []) if coach is not None else [])
    if not g and not cg:
        return ""
    out = ["LEADER COMPARISON (time lost to the class leader; positive = the driver is slower):"]
    if g.get("lead"):
        out.append("The driver leads the class, so there is no class leader ahead to compare with.")
        return " ".join(out)
    if g:
        out.append(f"Class leader: {g['leader']}.")
        for k, what in (("best", "best laps"), ("last", "last laps")):
            loss = g.get(k)
            if loss:
                w = _worst(loss)
                out.append(f"Sectors, {what} (the game's timing): {_secs(loss)}; total {sum(loss):+.2f} s"
                           + (f"; most lost in {w}." if w else "; no sector lost."))
        if not g.get("best") and not g.get("last"):
            out.append("No sector times from the game for both cars yet.")
    if cg:
        lost = [(c, x) for c, x in cg if x > 0.005]
        who = getattr(lead, "driver", "") or "the leader"
        if lost:
            out.append(f"Corners, your best lap this session ({mine.time:.3f}) against {who}'s fastest recorded lap "
                       f"({lead.time:.3f}), each corner from its entry to the next corner: most lost in "
                       + "; ".join(f"{_corner(c)} {x:.2f} s" for c, x in lost[:top]) + ".")
        gained = [(c, x) for c, x in cg if x < -0.005]
        if gained:
            c, x = gained[-1]
            out.append(f"Quickest against the leader: {_corner(c)} ({abs(x):.2f} s gained).")
    elif g:
        out.append("Corner by corner is not known from telemetry: the leader's lap has not been recorded (only in LMU races, with the "
                   "race reference set to leader, once the leader completes a clean lap); use LEADER'S CORNERS when it is given.")
    return " ".join(out)


def lookup(svc) -> str:
    """The `leader` lookup: the sectors and every corner."""
    txt = report(svc, top=99)
    return txt or ("Nothing to compare with the class leader yet: no sector times from the game and no recorded "
                   "leader lap (not in a race, or no laps completed).")
