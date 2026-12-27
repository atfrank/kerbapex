"""What the engineer has said lately, so an unprompted call does not come back within a few laps unless something changed.

A call counts as said only once it has been heard: `later()` gives the function the speaker runs after playing it. One that
was dropped (no straight in time, the driver cut in, no voice) may be made again at the next chance."""
from __future__ import annotations

from typing import Callable, Hashable

REPEAT_LAPS = 3            # the same call again at the earliest this many laps later


class Recall:
    def __init__(self, laps: int = REPEAT_LAPS, grow: bool = False):
        self.laps = laps
        self.grow = grow                   # each time it is heard unchanged, the wait until the next time doubles
        self.times: dict = {}              # call -> how often it was heard unchanged
        self.said: dict = {}               # call -> (lap it was heard on, the number it was about)

    def due(self, key: Hashable, lap: int, value: float = 0.0, tol: float = 0.0) -> bool:
        """True when the call may be made: never heard, long enough ago, its number moved by more than `tol`, or the lap
        count went back (another session)."""
        was = self.said.get(key)
        wait = self.laps * 2 ** (self.times.get(key, 1) - 1) if self.grow else self.laps
        return was is None or not 0 <= lap - was[0] < wait or abs(value - was[1]) > tol

    def note(self, key: Hashable, lap: int, value: float = 0.0) -> None:
        was = self.said.get(key)
        self.times[key] = self.times.get(key, 0) + 1 if was is not None and was[1] == value and lap >= was[0] else 1
        self.said[key] = (lap, value)

    def later(self, *calls: tuple) -> Callable[[], None]:
        """For Msg.said: notes each (key, lap[, value]) once the call has been heard."""
        def heard() -> None:
            for c in calls:
                self.note(*c)
        return heard

    def clear(self) -> None:
        self.said.clear()
        self.times.clear()
