"""What the engineer has said lately, so an unprompted call does not come back within a few laps unless something changed.

A call counts as said only once it has been heard: `later()` gives the function the speaker runs after playing it. One that
was dropped (no straight in time, the driver cut in, no voice) may be made again at the next chance."""
from __future__ import annotations

from typing import Callable, Hashable

REPEAT_LAPS = 3            # the same call again at the earliest this many laps later


class Recall:
    def __init__(self, laps: int = REPEAT_LAPS):
        self.laps = laps
        self.said: dict = {}               # call -> (lap it was heard on, the number it was about)

    def due(self, key: Hashable, lap: int, value: float = 0.0, tol: float = 0.0) -> bool:
        """True when the call may be made: never heard, long enough ago, its number moved by more than `tol`, or the lap
        count went back (another session)."""
        was = self.said.get(key)
        return was is None or not 0 <= lap - was[0] < self.laps or abs(value - was[1]) > tol

    def note(self, key: Hashable, lap: int, value: float = 0.0) -> None:
        self.said[key] = (lap, value)

    def later(self, *calls: tuple) -> Callable[[], None]:
        """For Msg.said: notes each (key, lap[, value]) once the call has been heard."""
        def heard() -> None:
            for c in calls:
                self.note(*c)
        return heard

    def clear(self) -> None:
        self.said.clear()
