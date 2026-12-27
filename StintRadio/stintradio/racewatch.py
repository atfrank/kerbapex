"""The engineer's race awareness: fuel to the flag and the last lap to box, the fill on pit entry, laps/time to go,
flags and penalties, tyre wear, rain, and faster cars closing from behind. Everything comes from one plain snapshot of
the game's live data per second (LiveReader.race_snapshot), so it is testable without the game; nothing is guessed.

Where the game's header does not say what a number means (the direction of tyre wear), the first reading of each stint
settles it; contact is not called because the header gives no scale for the impact magnitude."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from driverdirector.phrasing import w as words

from .engineer import Msg
from .recall import Recall
from .tyrewindow import TyreWindow

UNLIMITED = 1_000_000          # mMaxLaps is LONG_MAX when the race is timed
LAP_FLAGS = {10: "ten", 5: "five", 3: "three", 2: "two"}
TIME_MARKS = (30, 15, 10, 5)   # minutes to go
WHEELS = ["front left", "front right", "rear left", "rear right"]
TYRE_STEPS = (0.5, 0.75)       # fraction of tyre worn at which it is called
TRAFFIC_GAP_S = 3.0            # a car of another class behind is called within this gap, in seconds
TRAFFIC_WINDOW = 4.0           # seconds of gap readings that must all show it gaining
TRAFFIC_MIN_SPAN = 3.0         # at least this many seconds (and four readings) of them before a call
TRAFFIC_MIN_CLOSING = 2.0      # m/s: slower than this is not closing, just following
SLOW_KMH = 30.0                # slower than this the driver is standing or has spun
TRAFFIC_QUIET_S = 25.0         # between two calls about faster cars: one stands for the group behind it
FASTER_CLASS = 0.98            # a class whose best lap is this much of ours or less is a faster class
TRAFFIC_ALONGSIDE = 10.0       # m: nearer than this they are beside us already
TRAFFIC_JUMP = 150.0           # m/s of gap change between readings: a jump, not driving


def _cls(v) -> str:
    """A class name made comparable: '' when the game gives none."""
    return v.strip().lower() if isinstance(v, str) else ""


def _lap_time(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 3600 else None


def _say_gap(secs: float) -> str:
    if secs < 1:
        return "under a second"
    whole = int(round(secs))
    return f"about {words(whole)} {'second' if whole == 1 else 'seconds'}"


def say_litres(x: float) -> str:
    if x >= 10:
        return f"{words(int(round(x)))} litres"
    whole, tenth = int(x), int(round((x - int(x)) * 10)) % 10
    return f"{words(whole)} point {words(tenth)} litres" if tenth else f"{words(whole)} litres"


@dataclass
class RaceWatch:
    talk: str = "normal"                       # quiet | normal | chatty
    _lap: Optional[int] = None
    _lap_t: float = 0.0
    _lap_fuel: Optional[float] = None
    _pitted: bool = False
    _use: list = field(default_factory=list)       # litres per clean lap
    _times: list = field(default_factory=list)     # seconds per clean lap
    _fuel_said: float = -1e9
    _fuel_tight: bool = False                      # told to save fuel and not yet told it worked
    _fuel_hand: Optional[int] = None               # laps in hand when "fuel's good" was last said
    plan: object = None                            # the latest stint Plan (plan.Plan)
    _lap_calls: int = 0
    _fired: set = field(default_factory=set)
    _phase: Optional[int] = None
    _start: str = ""
    _yellow: Optional[int] = None
    _sector: tuple = (0, 0, 0)
    _yellow_said: float = -1e9      # session time the last local-yellow call was made
    _yellow_heard: Recall = field(default_factory=Recall)      # sector -> the lap its yellow was last heard
    _yellow_seen: dict = field(default_factory=dict)           # sector -> (lap, session time) it was last yellow
    _flag: int = 0
    _place_was: Optional[int] = None               # the place last known or said
    _place_new: Optional[tuple] = None             # (a different place, since when)
    _place_said: float = -1e9
    _pen: int = 0
    _in_pits: bool = False
    _wear_mode: Optional[bool] = None              # True: the game's wear counts down from 1 (fraction left)
    _wear_steps: set = field(default_factory=set)
    _raining: bool = False
    _wet_said: bool = False
    traffic_gap: float = TRAFFIC_GAP_S             # a car of another class is called within this many seconds
    _gaps: dict = field(default_factory=dict)      # car id -> [(time, gap behind us in metres)] over TRAFFIC_WINDOW
    _traffic_said: dict = field(default_factory=dict)
    _traffic_last: float = -1e9
    _my_d: Optional[tuple] = None                  # (time, our lap distance) at the last snapshot
    tyre_window: TyreWindow = field(default_factory=TyreWindow)   # "tyres up to temperature" after the out-lap

    def update(self, s: dict) -> list[Msg]:
        out: list[Msg] = []
        me, race = s["me"], s["session"] >= 10
        self._start = s.get("start", "")           # racestart: "grid", "away", "lap one", or ""
        self._flags(s, me, out)
        self._weather(s, out)
        self._tyres(s, me, out)
        try:
            out += self.tyre_window.update(s)
        except Exception:                          # the tyre window must never stop the race calls
            pass
        if self._start:                            # the whole field is nose to tail
            self._gaps.clear()
        else:
            self._traffic(s, me, out)
        if race:
            self._place(s, me, out)
            self._progress(s, me, out)
            self._fuel(s, me, out)
        self._in_pits = me["in_pits"]
        if self.talk == "quiet":
            out = [m for m in out if m.priority < 2]
        return out

    # ---- places won and lost -------------------------------------------------------------------------------------
    PLACE_HOLD_S = 4.0             # a new place must last this long: side by side it flips back and forth
    PLACE_QUIET_S = 20.0           # and calls are at least this far apart

    def _place(self, s: dict, me: dict, out: list) -> None:
        """"Up to P5." / "Down to P7.", once the place is settled. Not on the first lap, in the pits or under yellow, where places
        shuffle for other reasons."""
        now, place = s["t"], me.get("place")
        if not isinstance(place, int) or place < 1 or me["in_pits"] or me["laps"] < 1 or me["finish"] or s["phase"] == 6:
            self._place_was, self._place_new = place, None
            return
        if self._place_was is None or place == self._place_was:
            self._place_was, self._place_new = place, None
            return
        if self._place_new is None or self._place_new[0] != place:
            self._place_new = (place, now)
        if now - self._place_new[1] < self.PLACE_HOLD_S or 0 <= now - self._place_said < self.PLACE_QUIET_S:
            return
        out.append(Msg(f"{'Up' if place < self._place_was else 'Down'} to P{place}.", priority=1, expires=12, kind="place"))
        self._place_was, self._place_new, self._place_said = place, None, now

    # ---- laps and time to go -------------------------------------------------------------------------------------
    def laps_to_go(self, s: dict) -> Optional[float]:
        """Laps (fractions allowed) left in the race: a lap race counts them, a timed one divides the clock by the
        typical lap time."""
        me = s["me"]
        if s["max_laps"] < UNLIMITED:
            return max(0.0, s["max_laps"] - me["laps"] - self._lap_frac(s))
        if s["end_t"] > 0 and self._times:
            typical = sum(self._times[-3:]) / len(self._times[-3:])
            return max(0.0, (s["end_t"] - s["t"]) / typical)
        return None

    @staticmethod
    def _lap_frac(s: dict) -> float:
        return s["me"]["dist"] / s["track_len"] if s["track_len"] else 0.0

    def _progress(self, s: dict, me: dict, out: list) -> None:
        if me["finish"] == 1 and "flag" not in self._fired:
            self._fired.add("flag")
            out.append(Msg(f"That's the chequered flag. P{me['place']}. Well done.", priority=1, expires=30, kind="finish"))
            return
        if s["max_laps"] < UNLIMITED:
            togo = s["max_laps"] - me["laps"]
            key = ("laps", togo)
            if me["laps"] < 1:                                 # the race is only starting: its length is no news
                return
            if togo in LAP_FLAGS and key not in self._fired:
                self._fired.add(key)
                out.append(Msg(f"{LAP_FLAGS[togo].capitalize()} laps to go.", priority=2, expires=20, kind="progress"))
            elif togo == 1 and "last" not in self._fired:
                self._fired.add("last")
                out.append(Msg("Last lap. Bring it home.", priority=1, expires=20, kind="progress"))
        elif s["end_t"] > 0:
            left = (s["end_t"] - s["t"]) / 60
            for mark in TIME_MARKS:                            # a fifteen-minute race does not begin with "fifteen minutes to go"
                if mark * 60 > s["end_t"] - 120:
                    self._fired.add(("time", mark))
            for mark in TIME_MARKS:
                if left <= mark and ("time", mark) not in self._fired and left > mark - 2:
                    self._fired.add(("time", mark))
                    out.append(Msg(f"{words(mark).capitalize()} minutes to go.", priority=2, expires=20, kind="progress"))
            for mark in TIME_MARKS:                            # a mark already passed is not called late
                if left < mark - 2:
                    self._fired.add(("time", mark))

    # ---- fuel ----------------------------------------------------------------------------------------------------
    def _fuel(self, s: dict, me: dict, out: list) -> None:
        lap, fuel = s["lap"], s["fuel"]
        if self._lap is None:
            self._lap, self._lap_t, self._lap_fuel = lap, s["t"], fuel
            return
        if me["in_pits"] and not self._in_pits and s["fuel_cap"] > 0:      # just came into the pits: the fill
            m = self._fill(s, me)
            if m:
                out.append(m)
        if me["in_pits"]:
            self._pitted = True
        if lap == self._lap:
            return
        if self._lap_fuel is not None and not self._pitted and 0 < self._lap_fuel - fuel < s["fuel_cap"] / 2 \
                and s["phase"] != 6:
            self._use.append(self._lap_fuel - fuel)
            self._times.append(s["t"] - self._lap_t)
            del self._use[:-4], self._times[:-4]
        self._lap, self._lap_t, self._lap_fuel, self._pitted = lap, s["t"], fuel, me["in_pits"]
        self._lap_calls += 1
        m = self._fuel_call(s, me)
        if m:
            out.append(m)

    def per_lap(self) -> Optional[float]:
        return sum(self._use[-3:]) / len(self._use[-3:]) if self._use else None

    def _fuel_call(self, s: dict, me: dict) -> Optional[Msg]:
        use, togo = self.per_lap(), self.laps_to_go(s)
        if not use or togo is None or len(self._use) < 2:
            return None
        from .plan import make_plan, say_plan
        in_tank = s["fuel"] / use
        need = math.ceil(togo)
        old = self.plan
        self.plan = new = make_plan(me["laps"], togo, s["fuel"], s["fuel_cap"], use)
        if new.stops and new.stops[0].lap == me["laps"] + 1:       # this is the lap to come in
            return Msg(f"Box this lap. Fill {say_litres(new.stops[0].fill)}.", priority=0, expires=30, kind="fuel")
        changed = old is None or [x.lap for x in new.stops] != [x.lap for x in old.stops]
        margin = in_tank - need
        box_by = me["laps"] + int(in_tank) - 1               # keep a lap in hand
        if margin < 0:
            if in_tank < 3:
                return Msg(f"Fuel is critical, {words(max(0, int(in_tank)))} laps left. Box now.", priority=0, expires=15,
                           kind="fuel")
            replanned = changed and old is not None and bool(old.stops)      # the plan moved since it was last said
            if self._lap_calls - self._fuel_said >= 3 or self._fuel_said < 0 or replanned:
                self._fuel_said = self._lap_calls
                if replanned:
                    return Msg("Plan has changed. " + say_plan(new), priority=1, expires=30, kind="fuel")
                extra = f" {say_plan(new)}" if len(new.stops) > 1 else ""
                return Msg(f"Fuel for {words(int(in_tank))} more laps, {words(need)} to go. You'll need a stop, box by "
                           f"the end of lap {words(box_by)}.{extra}", priority=1, expires=30, kind="fuel")
        elif margin < 0.6:
            if self._lap_calls - self._fuel_said >= 3 or self._fuel_said < 0:
                self._fuel_said = self._lap_calls
                if self._fuel_tight:
                    return Msg(f"Fuel's still marginal. Keep saving, about {say_litres(use * 0.05)} a lap.", priority=1, expires=30, kind="fuel")
                self._fuel_tight = True
                return Msg(f"Fuel is tight to the flag. Lift and coast a little, about {say_litres(use * 0.05)} a lap.",
                           priority=1, expires=30, kind="fuel")
        elif self._fuel_tight and margin >= 0.8:                 # it was tight and is not any more: once, then no more of it
            self._fuel_tight, self._fuel_said, self._fuel_hand = False, self._lap_calls, int(margin)
            return Msg("That's the fuel saved, you'll make the flag. You can push again.", priority=1, expires=30, kind="fuel")
        elif (self._lap_calls - self._fuel_said >= (2 if self.talk == "chatty" else 6)
              and (self.talk == "chatty" or int(margin) != self._fuel_hand)):      # the same news is not said again
            self._fuel_said, self._fuel_hand = self._lap_calls, int(margin)
            return Msg(f"Fuel's good to the flag, about {words(int(margin))} {'lap' if int(margin) == 1 else 'laps'} in hand.", priority=2, expires=25,
                       kind="fuel")
        return None

    def _fill(self, s: dict, me: dict) -> Optional[Msg]:
        use, togo = self.per_lap(), self.laps_to_go(s)
        if not use or togo is None:
            return None
        want = use * (math.ceil(togo) + 1) - s["fuel"]           # to the flag with a lap in hand
        room = s["fuel_cap"] - s["fuel"]
        if want <= 0:
            return Msg("No fuel needed, you can get to the end.", priority=1, expires=40, kind="fuel")
        if want > room:
            return Msg(f"Fill it, {say_litres(room)}. That won't get you to the end, there's another stop.", priority=1,
                       expires=40, kind="fuel")
        return Msg(f"Fuel to the end is {say_litres(want)}.", priority=1, expires=40, kind="fuel")

    # ---- flags, penalties ----------------------------------------------------------------------------------------
    def _flags(self, s: dict, me: dict, out: list) -> None:
        phase, yellow, sector = s["phase"], s["yellow_state"], tuple(s["sector_flags"])
        if self._phase is not None:
            if phase == 6 and self._phase != 6:
                out.append(Msg("Safety car. Full course yellow, keep to the delta.", priority=0, expires=15, kind="flag"))
            elif phase == 5 and self._phase == 6:
                out.append(Msg("Green flag, we're racing again.", priority=0, expires=15, kind="flag"))
            elif phase == 7 and self._phase != 7:
                out.append(Msg("Session stopped.", priority=1, expires=20, kind="flag"))
        if self._yellow is not None and yellow != self._yellow and phase == 6:
            if yellow == 4:
                out.append(Msg("Pits are open.", priority=1, expires=20, kind="flag"))
            elif yellow == 2:
                out.append(Msg("Pits are closed.", priority=1, expires=20, kind="flag"))
        lap, now = me["laps"], s["t"]
        speed = s.get("speed")
        starting = self._start in ("grid", "away")
        if starting or (me.get("in_pits") and speed is not None and speed < SLOW_KMH):
            sector = (0, 0, 0)                     # not now; one that is still out afterwards is a real one, and called then
        elif speed is not None and speed < SLOW_KMH:
            self._sector = sector                  # we are the slow car: it is for the others
        fresh = [i for i in range(3) if sector[i] and not self._sector[i] and self._yellow_news(i, lap, now)]
        if fresh and phase != 6 and now - self._yellow_said > 45:
            self._yellow_said = now
            out.append(Msg("Local yellow ahead, careful.", priority=0, expires=8, kind="flag",
                           said=self._yellow_heard.later(*((i, lap) for i in fresh))))
        for i in range(3):
            if sector[i]:
                self._yellow_seen[i] = (lap, now)
        if me["flag"] == 6 and self._flag != 6 and not starting:
            out.append(Msg("Blue flag, faster car behind. Let them by.", priority=0, expires=10, kind="flag"))
        pen = me["penalties"]
        if pen > self._pen:
            out.append(Msg("You have a penalty. Check the screen.", priority=0, expires=20, kind="penalty"))
        elif pen < self._pen and pen == 0:
            out.append(Msg("Penalty cleared.", priority=1, expires=20, kind="penalty"))
        self._phase, self._yellow, self._sector, self._flag, self._pen = phase, yellow, sector, me["flag"], pen

    YELLOW_CLEAR_S = 300.0         # clear for this long (or a whole lap): the next yellow there is a new incident

    def _yellow_news(self, i: int, lap: int, now: float) -> bool:
        """Whether a yellow coming out in sector `i` is worth a call: not the same one flickering or still being cleared,
        which the driver heard about within the last few laps. Another sector, or one that had been clear for a whole lap, is a new
        incident and always called."""
        if self._yellow_heard.due(i, lap):
            return True
        seen_lap, seen_t = self._yellow_seen.get(i, (lap, now))
        return lap - seen_lap >= 2 or not 0 <= now - seen_t < self.YELLOW_CLEAR_S

    # ---- weather -------------------------------------------------------------------------------------------------
    def _weather(self, s: dict, out: list) -> None:
        rain, wet = s["raining"], s["wetness"]
        on_wets = "wet" in s["tyre"].lower()
        if rain >= 0.05 and not self._raining:
            self._raining = True
            out.append(Msg("It's started to rain.", priority=1, expires=20, kind="weather"))
        elif rain < 0.02 and self._raining:
            self._raining = False
            out.append(Msg("Rain has stopped, the track will start to dry.", priority=2, expires=25, kind="weather"))
        if wet >= 0.35 and not on_wets and not self._wet_said:
            self._wet_said = True
            out.append(Msg("Track's getting properly wet. Think about wets.", priority=1, expires=30, kind="weather"))
        elif wet < 0.15 and on_wets and self._wet_said:
            self._wet_said = False
            out.append(Msg("Track is drying out, slicks soon.", priority=2, expires=30, kind="weather"))
        elif wet < 0.15 and not on_wets:
            self._wet_said = False

    # ---- tyres ---------------------------------------------------------------------------------------------------
    def tyre_wear(self, s: dict) -> tuple[float, str]:
        """(fraction worn on average, the worst wheel's name)."""
        wear = s["wear"]
        if self._wear_mode is None:
            self._wear_mode = sum(wear) / 4 > 0.5               # new tyres read near 1 when it counts down, near 0 when up
        worn = [1 - x if self._wear_mode else x for x in wear]
        return sum(worn) / 4, WHEELS[max(range(4), key=lambda i: worn[i])]

    def _tyres(self, s: dict, me: dict, out: list) -> None:
        wear = s["wear"]
        avg, _ = self.tyre_wear(s)
        worn = [1 - x if self._wear_mode else x for x in wear]
        if avg < 0.1 and self._wear_steps:                       # fresh tyres after a stop: start over
            self._wear_steps = set()
        if me["in_pits"]:
            return
        for step in TYRE_STEPS:
            if avg >= step and step not in self._wear_steps:
                self._wear_steps.add(step)
                worst = WHEELS[max(range(4), key=lambda i: worn[i])]
                if step == TYRE_STEPS[0]:
                    out.append(Msg(f"Tyres are about half gone. The {worst} is working hardest.", priority=2, expires=25,
                                   kind="tyres"))
                else:
                    out.append(Msg(f"Tyres are well worn, {words(int(round(avg * 100)))} percent. Worst is the {worst}.",
                                   priority=1, expires=25, kind="tyres"))

    # ---- traffic -------------------------------------------------------------------------------------------------
    def _traffic(self, s: dict, me: dict, out: list) -> None:
        """A car of another class really behind us on track, within `traffic_gap` seconds and gaining: said once a
        minute per car, with its class, its place and the gap as it is now.

        Every condition is checked before it is said, so a wrong call is worse than none:
        - class: both classes known and different (a car of our own class is a battle, not traffic);
        - position: a real place, racing (not in the pits, not finished), and behind us on track by distance, not
          alongside and not a lap's wrap away;
        - the gap: in seconds at their speed (ours plus the closing rate), at most `traffic_gap`;
        - gaining: the gap shrank over the last few seconds at every reading, not one noisy second, and when both lap
          times are known their last lap was faster than ours."""
        n, now = s["track_len"], s["t"]
        mine = self._my_speed(n, now, me["dist"])
        if not n or me["in_pits"]:
            self._gaps.clear()
            return
        my_cls, my_last = _cls(me.get("cls")), _lap_time(me.get("last"))
        if my_last is None:                                      # LMU's "me" may lack it; the car list has it
            my_last = next((_lap_time(c.get("last")) for c in s["cars"] if c.get("me")), None)
        seen = set()
        for c in s["cars"]:
            cid = c.get("id")
            seen.add(cid)
            if c.get("me") or c.get("in_pits") or c.get("finish", 0) or not my_cls:
                self._gaps.pop(cid, None)
                continue
            cls = _cls(c.get("cls"))
            if not cls or cls == my_cls:
                self._gaps.pop(cid, None)
                continue
            gap = (me["dist"] - c["dist"]) % n
            hist = [h for h in self._gaps.get(cid, []) if now - h[0] <= TRAFFIC_WINDOW]
            if hist and (now <= hist[-1][0] or abs(gap - hist[-1][1]) / (now - hist[-1][0]) > TRAFFIC_JUMP):
                hist = []                                         # a jump (pit exit, reset, the line): start over
            hist.append((now, gap))
            self._gaps[cid] = hist
            if not TRAFFIC_ALONGSIDE < gap < n / 2:              # beside us, or really ahead of us
                continue
            span = now - hist[0][0]
            if len(hist) < 4 or span < TRAFFIC_MIN_SPAN:
                continue
            if any(b[1] > a[1] + 1.0 for a, b in zip(hist, hist[1:])):        # grew at some reading: not steadily gaining
                continue
            closing = (hist[0][1] - gap) / span
            if closing < TRAFFIC_MIN_CLOSING or mine is None:
                continue
            gap_s = gap / max(mine + closing, 1.0)
            if gap_s > self.traffic_gap:
                continue
            their_last = _lap_time(c.get("last"))
            if my_last is not None and their_last is not None and their_last >= my_last:
                continue                                          # not quicker lap over lap: a blip, not traffic
            place = c.get("place")
            if not isinstance(place, int) or isinstance(place, bool) or place < 1:
                continue
            if now - self._traffic_said.get(cid, -1e9) <= 60 or 0 <= now - self._traffic_last < TRAFFIC_QUIET_S:
                continue
            if not self._really_faster(s["cars"], me, c, my_cls, cls):
                continue
            self._traffic_last = now
            self._traffic_said[cid] = now
            out.append(Msg(f"{c['cls'].strip()} car, P{place}, {_say_gap(gap_s)} behind and closing.", priority=0,
                           expires=8, kind="traffic"))
        for cid in [k for k in self._gaps if k not in seen]:
            del self._gaps[cid]

    @staticmethod
    def _really_faster(cars: list, me: dict, c: dict, my_cls: str, cls: str) -> bool:
        """Another class can be just as quick (two seasons of one series in the same race): those are rivals, and the gaps cover them.
        Traffic is a car that laps us, or whose class is clearly faster; when no lap times tell, one that is placed ahead of us."""
        if c.get("laps", 0) > me["laps"] + 1:
            return True
        best = {k: min((t for t in (_lap_time(x.get("best")) for x in cars if _cls(x.get("cls")) == k) if t), default=None) for k in (my_cls, cls)}
        if best[my_cls] and best[cls]:
            return best[cls] < best[my_cls] * FASTER_CLASS
        mine = me.get("place")
        return not isinstance(mine, int) or c["place"] < mine

    def _my_speed(self, n: float, now: float, dist: float) -> Optional[float]:
        """Our speed in m/s from the lap distance between two snapshots (None until there are two)."""
        prev, self._my_d = self._my_d, (now, dist)
        if not prev or not n or now - prev[0] < 0.2 or now - prev[0] > 5:
            return None
        v = ((dist - prev[1]) % n) / (now - prev[0])
        return v if v < 150 else None                            # more than 540 km/h: a reset, not speed
