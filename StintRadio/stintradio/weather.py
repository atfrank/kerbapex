"""Weather for the engineer: when the rain started and how long it has lasted, and which way the track wetness is going.

Only what the game gives is used. LMU's live data (rFactor 2's ScoringInfoV01) has the rain now (`mRaining`), the
cloud (`mDarkCloud`, where the header has it) and the track wetness (`mAvgPathWetness`), but no forecast. So this module
keeps a short history of those readings and works out:
  - rain spells: when the rain started (session time) and how long it lasted, or has lasted so far;
  - the wetness trend: a straight-line fit over the last few minutes, in percent a minute, and, at that rate, the minutes
    until the track is wet enough for wets (35 %, RaceWatch's own threshold) or dry enough for slicks (15 %).
A real forecast is used only when an adapter puts one in the snapshot (`forecast`: a list of {"in_s": seconds from now,
"rain": 0..1}); no adapter does yet, because no verified source for LMU's forecast is known. Without one the engineer says
there is no forecast, never guesses one. RaceRoom has no weather data at all (`weather_data` False in its snapshot).
Everything is plain arithmetic on snapshots, so it is testable without the game."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

RAIN_ON = 0.05          # the same thresholds RaceWatch uses for its rain calls
RAIN_OFF = 0.02
WETS_AT = 0.35          # RaceWatch: "think about wets"
SLICKS_AT = 0.15        # RaceWatch: "slicks soon"
STEP_S = 10.0           # keep one reading every ten seconds
KEEP_S = 3600.0         # an hour of readings (360 points)
TREND_S = 180.0         # the trend is fitted over the last three minutes
MIN_TREND_S = 60.0      # and needs at least a minute of readings
STEADY = 0.005          # under half a percent a minute is steady
MAX_SPELLS = 20


@dataclass
class Spell:
    start: float                     # session time the rain started
    end: Optional[float] = None      # session time it stopped (None: still raining)
    peak: float = 0.0                # heaviest rain in it, 0..1

    def length(self, now: float) -> float:
        return max(0.0, (self.end if self.end is not None else now) - self.start)


@dataclass
class WeatherLog:
    points: list = field(default_factory=list)      # (t, rain, wetness, cloud or None)
    spells: list = field(default_factory=list)      # Spell, oldest first
    forecast: Optional[list] = None                 # the adapter's forecast at the last reading, if any
    no_data: bool = False                           # the game gives no weather (RaceRoom)
    _last_t: float = -1e18

    def update(self, snap: Optional[dict]) -> None:
        if not snap:
            return
        try:
            t, rain, wet = float(snap["t"]), float(snap["raining"]), float(snap["wetness"])
        except (KeyError, TypeError, ValueError):
            return
        self.no_data = snap.get("weather_data") is False
        if self.no_data:
            return
        if self.points and t < self.points[-1][0] - 1.0:      # the clock went back: a new session
            self.points.clear()
            self.spells.clear()
            self._last_t = -1e18
        fc = snap.get("forecast")
        self.forecast = fc if isinstance(fc, list) else None
        cloud = snap.get("cloud")
        cloud = float(cloud) if isinstance(cloud, (int, float)) and 0.0 <= cloud <= 1.0 else None
        rain, wet = min(1.0, max(0.0, rain)), min(1.0, max(0.0, wet))
        # rain spells follow every reading, so a short shower is not missed between the stored points
        cur = self.spells[-1] if self.spells and self.spells[-1].end is None else None
        if cur is None and rain >= RAIN_ON:
            self.spells.append(Spell(start=t, peak=rain))
            del self.spells[:-MAX_SPELLS]
        elif cur is not None:
            cur.peak = max(cur.peak, rain)
            if rain < RAIN_OFF:
                cur.end = t
        if t - self._last_t >= STEP_S:
            self._last_t = t
            self.points.append((t, rain, wet, cloud))
            while self.points and self.points[0][0] < t - KEEP_S:
                self.points.pop(0)

    # ---- what it means -------------------------------------------------------------------------------------------
    def now(self) -> Optional[float]:
        return self.points[-1][0] if self.points else None

    def trend(self) -> Optional[float]:
        """Wetness change per minute (0..1 units) over the last TREND_S, or None with under a minute of readings."""
        if not self.points:
            return None
        t1 = self.points[-1][0]
        pts = [(t, w) for t, _r, w, _c in self.points if t >= t1 - TREND_S]
        if len(pts) < 3 or pts[-1][0] - pts[0][0] < MIN_TREND_S:
            return None
        n = len(pts)
        mt = sum(p[0] for p in pts) / n
        mw = sum(p[1] for p in pts) / n
        den = sum((p[0] - mt) ** 2 for p in pts)
        if den <= 0:
            return None
        return sum((p[0] - mt) * (p[1] - mw) for p in pts) / den * 60.0

    def to_threshold(self) -> Optional[tuple[str, float]]:
        """("wets", minutes) when the track is getting wetter and is under the wets mark, ("slicks", minutes) when it is
        drying and over the slicks mark; None when steady, already past the mark, or not known."""
        rate, w = self.trend(), (self.points[-1][2] if self.points else None)
        if rate is None or w is None or abs(rate) < STEADY:
            return None
        if rate > 0 and w < WETS_AT:
            return "wets", (WETS_AT - w) / rate
        if rate < 0 and w > SLICKS_AT:
            return "slicks", (w - SLICKS_AT) / -rate
        return None

    def forecast_rain(self) -> Optional[tuple[float, Optional[float]]]:
        """From the adapter's forecast: (seconds until rain, seconds it lasts or None if it runs past the forecast), or
        None when there is no forecast or no rain in it."""
        fc = []
        for p in self.forecast or []:
            try:
                fc.append((float(p["in_s"]), float(p["rain"])))
            except (KeyError, TypeError, ValueError):
                continue
        fc.sort()
        start = next((s for s, r in fc if r >= RAIN_ON), None)
        if start is None:
            return None
        stop = next((s for s, r in fc if s > start and r < RAIN_OFF), None)
        return start, (stop - start if stop is not None else None)


def _mins(s: float) -> str:
    m = s / 60.0
    if m < 1:
        return "under a minute"
    if m < 1.5:
        return "about a minute"
    return f"about {m:.0f} minutes"


def _rate(r: float) -> str:
    return f"{abs(r) * 100:.1f} percent a minute"


def report(log: Optional[WeatherLog], snap: Optional[dict]) -> str:
    """The WEATHER facts for the engineer, '' when nothing is known."""
    if log is None or not snap:
        return ""
    if log.no_data:
        return "WEATHER: this game gives no rain, wetness or forecast data."
    if not log.points:
        return ""
    t, rain, wet, cloud = log.points[-1]
    t = max(t, float(snap.get("t", t)))
    lines = ["WEATHER (from the game's live data):"]
    cur = log.spells[-1] if log.spells and log.spells[-1].end is None else None
    if cur is not None:
        lines.append(f"Raining now ({rain:.0%} intensity), started {_mins(t - cur.start)} ago.")
    else:
        lines.append("Dry now." + (f" Cloud {cloud:.0%}." if cloud is not None else ""))
    done = [s for s in log.spells if s.end is not None]
    if done:
        last = done[-1]
        lines.append(f"Last rain stopped {_mins(t - last.end)} ago after lasting {_mins(last.length(t))}.")
    rate = log.trend()
    if rate is None:
        lines.append(f"Track wetness {wet:.0%}; trend not known yet (needs a minute of readings).")
    elif abs(rate) < STEADY:
        lines.append(f"Track wetness {wet:.0%}, steady.")
    else:
        lines.append(f"Track wetness {wet:.0%}, {'rising' if rate > 0 else 'falling'} {_rate(rate)} over the last "
                     f"{min(TREND_S, t - log.points[0][0]) / 60:.0f} minutes.")
        th = log.to_threshold()
        if th:
            mark = "wet enough for wets (35%)" if th[0] == "wets" else "dry enough for slicks (15%)"
            lines.append(f"At that rate the track is {mark} in {_mins(th[1] * 60)}.")
    fr = log.forecast_rain()
    if log.forecast:
        if fr is None:
            lines.append("Forecast: no rain in the game's forecast.")
        else:
            lines.append(f"Forecast: rain expected in {_mins(fr[0])}"
                         + (f", lasting {_mins(fr[1])}." if fr[1] is not None else ", lasting past the end of the forecast."))
    else:
        lines.append("Forecast: the game does not share its forecast with StintRadio, so when rain will come and how long "
                     "it will last cannot be known in advance; only the rain so far and the wetness trend are known.")
    return "\n".join(lines)


def say(log: Optional[WeatherLog], snap: dict) -> str:
    """One short spoken weather line (the "weather" job topic), from the log when it has readings."""
    from driverdirector.phrasing import w as words
    wet = int(round(float(snap.get("wetness", 0.0)) * 100))
    if log is None or not log.points or log.no_data:
        if float(snap.get("raining", 0.0)) >= RAIN_ON:
            return f"It's raining, track wetness {words(wet)} percent."
        return f"Dry. Track wetness {words(wet)} percent."
    t = log.points[-1][0]
    cur = log.spells[-1] if log.spells and log.spells[-1].end is None else None
    if cur is not None:
        m = int(round((t - cur.start) / 60))
        text = (f"Raining for {words(m)} minute{'s' if m != 1 else ''}, track wetness {words(wet)} percent"
                if m >= 1 else f"It's just started raining, track wetness {words(wet)} percent")
    else:
        text = f"Dry. Track wetness {words(wet)} percent"
    rate = log.trend()
    if rate is not None and abs(rate) >= STEADY:
        text += ", rising" if rate > 0 else ", drying"
        th = log.to_threshold()
        if th and th[1] < 60:
            m = max(1, int(round(th[1])))
            text += f", {'wets' if th[0] == 'wets' else 'slicks'} in about {words(m)} minute{'s' if m != 1 else ''}"
    fr = log.forecast_rain()
    if fr is not None:
        m = max(1, int(round(fr[0] / 60)))
        text += f". Rain due in about {words(m)} minute{'s' if m != 1 else ''}"
    return text + "."
