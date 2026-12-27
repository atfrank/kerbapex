"""Where a race is in its first minutes, so the engineer talks like it: on the grid and off the line the whole field is nose to tail, so gaps,
a car behind, a yellow for a slow getaway and the usual braking points mean nothing yet.

GRID: before the lights go out (or the rolling start). AWAY: the first seconds after. LAP_ONE: the rest of the first lap. "": anything else."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

GRID, AWAY, LAP_ONE = "grid", "away", "lap one"
GREEN = 5                  # both games: phases below this are before the start (RaceRoom 1-4, Le Mans Ultimate 0-4)
RACE = 2                   # session_info's type


@dataclass
class RaceStart:
    AWAY_S = 30.0          # after green: yellows are still slow getaways, and nobody brakes where a flying lap does
    LAP_S = 150.0          # on a very long lap the field has spread out by now
    state: str = ""
    grid_place: Optional[int] = None
    lap_one_done: bool = False         # true for one reading: the first lap has just been finished
    _green: Optional[float] = None

    def update(self, info: Optional[dict], t: float, place: Optional[int] = None) -> str:
        phase = (info or {}).get("phase")
        self.lap_one_done = False
        if (info or {}).get("type") != RACE or not isinstance(phase, int) or phase < 0:
            self.state, self.grid_place, self._green = "", None, None
        elif phase < GREEN:
            if self.state != GRID:
                self.grid_place = None
            self.state, self._green = GRID, None
            if isinstance(place, int) and place > 0:
                self.grid_place = place
        elif (info.get("laps") or 0) > 0:
            self.state, self.lap_one_done, self._green = "", self._green is not None, None
        else:
            if self._green is None or t < self._green:
                self._green = t
            since = t - self._green
            self.state = AWAY if since < self.AWAY_S else LAP_ONE if since < self.LAP_S else ""
        return self.state
