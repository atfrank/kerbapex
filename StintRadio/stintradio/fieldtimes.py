"""The other cars' lap times (each car's last and best lap, and the best in each class), from the race snapshot, so the
engineer can answer "what times are the others doing?" on the radio.

Only what the game reports: a car with no completed lap has no time, and a time the game marks as missing (-1 or 0)
is left out rather than guessed. The snapshot's cars carry "last" and "best" (seconds) from both readers; a sim adapter
without them simply gives no times here."""
from __future__ import annotations

from typing import Optional

MAX_CARS = 12          # cars of the driver's own class listed in the facts (nearest by place); the lookup lists more


def _t(v) -> Optional[float]:
    """A lap time in seconds, or None when the game gives none (missing, -1, 0 or nonsense)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 10.0 < v < 3600.0 else None


def clock(t: Optional[float]) -> str:
    """103.4127 -> '1:43.413'; None -> 'none'."""
    if t is None:
        return "none"
    m, s = divmod(round(t, 3), 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


def _name(c: dict) -> str:
    return str(c.get("name", "")).split("#")[0].strip() or f"car {c.get('id', '?')}"


def rows(snap) -> list[dict]:
    """Every car in place order: name, place, class, last and best (None when not set), and whether it is the driver."""
    if not snap or not snap.get("cars"):
        return []
    out = [{"name": _name(c), "place": c.get("place", 0), "cls": str(c.get("cls", "")), "me": bool(c.get("me")),
            "last": _t(c.get("last")), "best": _t(c.get("best"))} for c in snap["cars"] if isinstance(c, dict)]
    return sorted(out, key=lambda r: (r["place"] if isinstance(r["place"], int) and r["place"] > 0 else 999))


def class_bests(rs: list[dict]) -> dict:
    """class -> the row holding that class's fastest best lap (classes where nobody has a lap are left out)."""
    best: dict = {}
    for r in rs:
        if r["best"] is not None and (r["cls"] not in best or r["best"] < best[r["cls"]]["best"]):
            best[r["cls"]] = r
    return best


def _car(r: dict, mine: Optional[dict]) -> str:
    who = "you" if r["me"] else r["name"]
    s = f"P{r['place']} {who}: last {clock(r['last'])}, best {clock(r['best'])}"
    if not r["me"] and mine and mine["best"] is not None and r["best"] is not None:
        d = r["best"] - mine["best"]
        s += f" ({abs(d):.3f} s {'slower' if d > 0 else 'quicker'} than your best)" if abs(d) >= 0.0005 else " (same as your best)"
    return s


def facts(snap, limit: int = MAX_CARS) -> str:
    """The FIELD LAP TIMES block for the engineer's facts ('' when no car has a lap time yet)."""
    rs = rows(snap)
    if not any(r["last"] is not None or r["best"] is not None for r in rs):
        return ""
    mine = next((r for r in rs if r["me"]), None)
    cb = class_bests(rs)
    out = ["FIELD LAP TIMES (the game's timing, minutes:seconds; 'none' = no lap yet):"]
    if cb:
        lead = []
        for cls, r in cb.items():
            who = "you" if r["me"] else r["name"]
            lead.append(f"{cls or 'overall'} {clock(r['best'])} by {who}")
        out.append("Fastest lap in each class: " + "; ".join(lead) + ".")
    if mine is not None:
        top = cb.get(mine["cls"])
        if top is not None and mine["best"] is not None and not top["me"]:
            out.append(f"Your best is {mine['best'] - top['best']:.3f} s off the class best.")
        same = [r for r in rs if r["cls"] == mine["cls"]]
        if len(same) > limit:                     # keep the cars around the driver, and the class leader
            k = same.index(mine)
            lo = max(0, min(k - limit // 2, len(same) - limit))
            keep = same[lo:lo + limit]
            if same[0] not in keep:
                keep = [same[0]] + keep[1:]
            same = keep
        out.append(f"Your class ({mine['cls'] or 'all cars'}): " + "; ".join(_car(r, mine) for r in same) + ".")
    else:
        out.append("Cars: " + "; ".join(_car(r, None) for r in rs[:limit]) + ".")
    return " ".join(out)


def lookup(snap, which: str = "mine", limit: int = 40) -> str:
    """The lookup tool's answer: every car of one class ('mine', 'all' or a class name), with last and best laps."""
    rs = rows(snap)
    if not rs:
        return "No timing for the other cars right now (not in a session, or the game gives none)."
    mine = next((r for r in rs if r["me"]), None)
    which = str(which or "mine").strip()
    if which.lower() in ("mine", "my", "own", "") and mine is not None:
        pick = [r for r in rs if r["cls"] == mine["cls"]]
    elif which.lower() in ("all", "every", "overall", "mine", "my", "own", ""):
        pick = rs
    else:
        pick = [r for r in rs if r["cls"].lower() == which.lower()] or [r for r in rs if which.lower() in r["cls"].lower()]
        if not pick:
            return f"No class called {which!r}; the classes are: " + ", ".join(sorted({r['cls'] for r in rs})) + "."
    return "; ".join(f"{_car(r, mine)} [{r['cls']}]" for r in pick[:limit]) + "."
