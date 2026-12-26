"""Tyres up to temperature: one radio call when all four tyres' tread temperatures reach the working window, for
example at the end of the out-lap, and a line for the engineer's facts ("are the tyres in the window?").

The window comes from the game when it gives one (RaceRoom: each tyre's own cold and hot temperature, `tyre_band_c`
in the snapshot). LMU gives none, so a rule-of-thumb window per compound name is used (WINDOWS below; not read from
the game, and said to be a rule of thumb in the facts). The tread temperature is the average across the tread:
LMU's `car.tyre_c`, RaceRoom's `tyre_tread_c`.

Only a call that is surely right is made:
- the tyres must have been seen cold first (below the window), so starting StintRadio mid-stint says nothing;
- all four at or above the bottom of the window for WARM_READS snapshots in a row (one a second), out of the pits;
- once per set of tyres: a pit visit, a new compound or a new session starts over, and so does a long cool-down (all
  four COOLED_BY degrees under the window for COOL_READS snapshots, e.g. behind a safety car), after which the call
  says the tyres are back in the window."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from driverdirector.phrasing import w as words

from .engineer import Msg

WHEELS = ("front left", "front right", "rear left", "rear right")
# Rule of thumb working windows (tread average, degrees C) by compound name. Not from the game: LMU publishes none.
WINDOWS = (("inter", (50.0, 85.0)), ("wet", (40.0, 75.0)), ("rain", (40.0, 75.0)), ("soft", (75.0, 100.0)),
           ("medium", (80.0, 105.0)), ("hard", (85.0, 110.0)))
DEFAULT_WINDOW = (80.0, 105.0)       # a slick whose compound name is not known
WARM_READS = 3                       # snapshots in a row with all four warm before the call
COOLED_BY = 10.0                     # degrees under the window that count as cooled right down
COOL_READS = 20                      # snapshots in a row that cool before the call is armed again
SANE = (-40.0, 250.0)                # a tread temperature outside this is a bad read


def compound_window(name: str) -> tuple[float, float]:
    low = (name or "").lower()
    for key, win in WINDOWS:
        if key in low:
            return win
    return DEFAULT_WINDOW


def _four(v) -> Optional[list]:
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    try:
        out = [float(x) for x in v]
    except (TypeError, ValueError):
        return None
    return out if all(SANE[0] < x < SANE[1] for x in out) else None


def readings(s: dict) -> Optional[tuple[list, list, bool]]:
    """(tread temperatures FL, FR, RL, RR; a (low, high) window per tyre; True when the window is the game's own),
    or None when the snapshot has no usable tyre temperatures."""
    car = s.get("car") if isinstance(s.get("car"), dict) else {}
    temps = _four(car.get("tyre_c")) or _four(s.get("tyre_tread_c"))
    if temps is None:
        return None
    band = s.get("tyre_band_c")
    if isinstance(band, (list, tuple)) and len(band) == 4:
        try:
            wins = [(float(a), float(b)) for a, b in band]
            if all(0 < a < b < SANE[1] for a, b in wins):
                return temps, wins, True
        except (TypeError, ValueError):
            pass
    win = compound_window(s.get("tyre") or "")
    return temps, [win] * 4, False


def _deg(x: float) -> str:
    return words(int(round(x)))


def asked_call(r: tuple, target: Optional[float] = None) -> str:
    """The words when the driver asked to be told: all four at or above `target` degrees, or, without one, at or above the
    bottom of their window. "" while a tyre is still below. A tyre over the window is named, and a window that is not
    the game's own is said to be a rule of thumb."""
    temps, wins, game = r
    if target is not None:
        return f"As you asked: all four tyres have reached {_deg(target)} degrees." if min(temps) >= target else ""
    if any(temps[k] < wins[k][0] for k in range(4)):
        return ""
    by = "" if game else " by my rule of thumb"
    hot = [k for k in range(4) if temps[k] > wins[k][1]]
    if hot:
        k = max(hot, key=lambda i: temps[i] - wins[i][1])
        return f"As you asked: tyres are warm{by}, but the {WHEELS[k]} is over the window at {_deg(temps[k])} degrees."
    return f"As you asked: all four tyres are in the window{by}, {_deg(min(temps))} to {_deg(max(temps))} degrees."


@dataclass
class TyreWindow:
    _armed: bool = False             # the tyres were seen cold, so the call may be made
    _said: bool = False              # the call was made for this set
    _warm: int = 0
    _cool: int = 0
    _seen: bool = False
    _compound: str = ""
    _t: Optional[float] = None
    _session: object = None
    _last: Optional[tuple] = None    # the latest readings, for the facts

    def _reset(self) -> None:
        self._armed = self._said = self._seen = False
        self._warm = self._cool = 0

    def told(self) -> None:
        """The driver asked for this call and is getting it (jobs.py): not said a second time for this set."""
        self._said, self._cool = True, 0

    def update(self, s: dict) -> list[Msg]:
        r = readings(s)
        self._last = r
        t, session, compound = s.get("t"), s.get("session"), (s.get("tyre") or "").strip().lower()
        if (session != self._session or compound != self._compound
                or (isinstance(t, (int, float)) and self._t is not None and t < self._t - 5)):
            self._reset()                                     # a new session, new tyres or the clock went back
        self._session, self._compound, self._t = session, compound, t if isinstance(t, (int, float)) else self._t
        if r is None:
            return []
        temps, wins, _ = r
        if (s.get("me") or {}).get("in_pits"):
            self._reset()                                     # maybe new tyres: armed again once seen cold
            return []
        cold = [k for k in range(4) if temps[k] < wins[k][0]]
        if not self._seen:
            self._seen = True
            self._armed = bool(cold)                          # already warm when first seen: nothing to call
        if self._said:
            if all(temps[k] < wins[k][0] - COOLED_BY for k in range(4)):
                self._cool += 1
                if self._cool >= COOL_READS:                 # cooled right down (a safety car): call them back in
                    self._said, self._armed, self._warm = False, True, 0
            else:
                self._cool = 0
            return []
        if cold:
            self._armed = True
            self._warm = 0
            return []
        if not self._armed:
            return []
        self._warm += 1
        if self._warm < WARM_READS:
            return []
        back = self._cool >= COOL_READS
        self._said, self._cool = True, 0
        return [Msg(self._call(temps, wins, s.get("tyre") or "", back), priority=1, expires=20, kind="tyres")]

    @staticmethod
    def _call(temps: list, wins: list, compound: str, back: bool) -> str:
        name = compound.strip().lower()
        what = (f"the {name}s" if not name.endswith("s") else f"the {name}") if name else "all four"
        head = ("Tyres are back in the window." if back else
                f"Tyres are up to temperature, {what} are in the window.")
        hot = [k for k in range(4) if temps[k] > wins[k][1]]
        if hot:
            k = max(hot, key=lambda i: temps[i] - wins[i][1])
            return f"{head} The {WHEELS[k]} is running hot at {_deg(temps[k])} degrees."
        return f"{head} All four between {_deg(min(temps))} and {_deg(max(temps))} degrees. You can push."

    def status(self) -> str:
        """One line for the engineer's facts: each tyre against its window, now."""
        if not self._last:
            return ""
        temps, wins, game = self._last
        src = "the game's own window" if game else (f"a rule of thumb for the {self._compound or 'unknown'} compound, "
                                                    "not from the game")
        parts = []
        for k in range(4):
            lo, hi = wins[k]
            state = "cold" if temps[k] < lo else "hot" if temps[k] > hi else "in the window"
            parts.append(f"{WHEELS[k]} {temps[k]:.0f} C {state}")
        lo, hi = wins[0]
        same = all(w == wins[0] for w in wins)
        return (f"TYRE WINDOW ({src}{f', {lo:.0f} to {hi:.0f} C' if same else ''}; tread average): " + ", ".join(parts)
                + (". Called on the radio for this set." if self._said else "."))
