"""Live commentary for a RaceRoom video, from the telemetry logged while the first pass played.

The log is (seconds into the raw recording, TelemetryFrame) about once a second. From it come the scenes (what happens when,
with the facts the narrator may use, said the way people speak), the same Scene objects the LMU commentary uses, so the
script is written by `commentary.generate_script` and voiced by `commentary.render_track` (Chatterbox for these videos).
Times in the scenes are seconds into the finished video."""
from __future__ import annotations

import gzip
import json
import random
import shutil
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import commentary as cm
from .phrasing import say_duration, say_gap, w
from .speech import _ordinal, say_name

START_KMH = 60.0          # the driver's car above this speed for the first time: the race is under way
STABLE_S = 4.0            # a place must hold this long to count (no flicker while two cars cross the line)
MIN_GAP_S = 7.0           # seconds between two scenes
CLOSE_S = 1.0             # a gap under this is a fight
FIGHT_HOLD_S = 8.0        # ...that lasts at least this long
QUIET_S = (45.0, 110.0)   # a status update after a quiet spell of somewhere between these (never on a fixed beat)
SAME_FIGHT_S = (80.0, 150.0)    # a fight with the same car is brought up again only after this long
CHAIN_S = 9.0             # place changes this close together are told as one story
MAX_SLOT = 14.0


def _place(n: int) -> str:
    return _ordinal(n) if n > 0 else "an unknown place"


def lap_words(seconds: float) -> str:
    """A lap time the way commentators say it: "one thirty-seven point seven"."""
    m, s = divmod(seconds, 60)
    whole, tenth = int(s), int(round((s - int(s)) * 10))
    if tenth == 10:
        whole, tenth = whole + 1, 0
    sec = f"oh {w(whole)}" if whole < 10 else w(whole)
    return f"{w(int(m))} {sec} point {w(tenth)}" if m else f"{w(whole)} point {w(tenth)} seconds"


def _track(name: str) -> str:
    """"Circuit Zandvoort - Modern" -> "Circuit Zandvoort": nobody says the layout's name."""
    return name.split(" - ")[0].strip()


def _net(a: int, b: int) -> str:
    n = abs(a - b)
    return f"{w(n)} place{'s' if n > 1 else ''}"


class _Field:
    """What else is going on in the race: the angles a quiet moment can be about. Each returns facts, or "" when there is nothing."""

    def __init__(self, pts, grid: int, driver: str, start_t: Optional[float]):
        self.pts, self.grid, self.driver = pts, grid, driver
        self.start = {d.name: d.place for d in pts[0][1].drivers if d.place > 0}
        self.start_t = start_t
        self.used: list[str] = []

    def at(self, t: float):
        return min(self.pts, key=lambda p: abs(p[0] - t))

    def _trend(self, t: float, ahead: bool) -> str:
        _, fr, me = self.at(t)
        step = -1 if ahead else 1
        other = next((d for d in fr.drivers if d.place == me.place + step), None)
        gap = me.gap_front if ahead else me.gap_behind
        if other is None or gap <= 0:
            return ""
        t0, fr0, me0 = self.at(t - 45.0)
        was = next((d for d in fr0.drivers if d.place == me0.place + step), None)
        old = me0.gap_front if ahead else me0.gap_behind
        where = "ahead of" if ahead else "behind"
        base = f"{other.name} is {say_gap(gap)} {where} {self.driver}"
        if t - t0 < 30.0 or was is None or was.name != other.name or old <= 0:
            return base + "."
        if abs(old - gap) < 0.5:
            return base + ", and that gap has hardly changed for most of a minute."
        return base + f"; less than a minute ago it was {say_gap(old)}, so the gap is {'shrinking' if gap < old else 'growing'}."

    def ahead(self, t):
        return self._trend(t, True)

    def behind(self, t):
        return self._trend(t, False)

    def progress(self, t):
        me = self.at(t)[2]
        if self.grid <= 0 or me.place <= 0:
            return ""
        how = (f"up {_net(self.grid, me.place)}" if me.place < self.grid else
               f"down {_net(self.grid, me.place)}" if me.place > self.grid else "exactly level")
        return f"{self.driver} started {_place(self.grid)} and is now {_place(me.place)}, {how} on the grid."

    def leader(self, t):
        _, fr, me = self.at(t)
        a, b = (next((d for d in fr.drivers if d.place == n), None) for n in (1, 2))
        if a is None or b is None or me.place <= 3 or b.gap_front <= 0:
            return ""
        return f"At the front of the race {a.name} leads {b.name} by {say_gap(b.gap_front)}."

    def mover(self, t):
        _, fr, me = self.at(t)
        up = [(self.start[d.name] - d.place, d) for d in fr.drivers if d.name in self.start and d.place > 0 and d.name != me.name]
        gain, d = max(up, key=lambda x: x[0], default=(0, None))
        return f"Elsewhere in the field {d.name} started {_place(self.start[d.name])} and is now {_place(d.place)}." if gain >= 5 else ""

    def elsewhere(self, t):
        """A fight between two other cars near the front, close for a while."""
        _, fr, me = self.at(t)
        _, fr0, _ = self.at(t - 10.0)
        for d in fr.drivers:
            front = next((x for x in fr.drivers if x.place == d.place - 1), None)
            before = next((x for x in fr0.drivers if x.name == d.name), None)
            if (front and before and 2 <= d.place <= 10 and me.name not in (d.name, front.name)
                    and 0 < d.gap_front < 0.8 and before.place == d.place and 0 < before.gap_front < 0.8):
                return (f"Elsewhere in the field there is a fight for {_place(front.place)}: {d.name} is "
                        f"{say_gap(d.gap_front)} behind {front.name}.")
        return ""

    def pace(self, t):
        _, fr, me = self.at(t)
        other = next((d for d in fr.drivers if d.place == me.place - 1), None)
        if other is None or me.last_lap <= 0 or other.last_lap <= 0 or abs(me.last_lap - other.last_lap) < 0.3:
            return ""
        quick, slow = (me, other) if me.last_lap < other.last_lap else (other, me)
        return (f"On their last laps {quick.name} was {say_gap(slow.last_lap - quick.last_lap)} quicker than {slow.name}, "
                f"and {other.name} is the next car ahead of {self.driver}.")

    ANGLES = ("ahead", "behind", "progress", "leader", "mover", "elsewhere", "pace")

    def something(self, t: float, rng: random.Random) -> tuple[str, str]:
        """One angle for a quiet moment at `t`, the ones not used lately first."""
        order = [a for a in self.ANGLES if a not in self.used] or list(self.ANGLES)
        rng.shuffle(order)
        order += [a for a in self.ANGLES if a not in order]
        for a in order:
            facts = getattr(self, a)(t)
            if facts and a not in self.used[-2:]:
                self.used = [x for x in self.used if x != a][-4:] + [a]
                return a, facts
        me = self.at(t)[2]
        return "", f"Lap {w(me.laps + 1)}, {self.driver} running {_place(me.place)}."


# How long a line may be, by the kind of moment: (length, weight). Drawn at random so the rhythm never settles.
LENGTHS = {"track": (("medium", 2), ("long", 2)), "form": (("medium", 3), ("short", 1)), "start": (("short", 2), ("snap", 1)),
           "overtake": (("snap", 2), ("short", 4), ("medium", 3)), "battle": (("short", 4), ("medium", 3), ("long", 2)),
           "best": (("snap", 2), ("short", 3)), "pit": (("short", 1),), "lastlap": (("short", 1),),
           "status": (("short", 2), ("medium", 3), ("long", 3)), "finish": (("long", 1),)}


def _length(kind: str, excite: int, before: list[str], rng: random.Random) -> str:
    opts = LENGTHS.get(kind, (("medium", 1),))
    if kind == "overtake" and excite == 2:                    # a big one deserves more than a gasp
        opts = (("medium", 2), ("long", 1))
    if len(before) > 1 and before[-1] == before[-2]:           # never three of a length in a row
        opts = [(n, k) for n, k in opts if n != before[-1]] or opts
    return rng.choices([n for n, _ in opts], [k for _, k in opts])[0]


def build_scenes(log: Sequence[tuple[float, object]], driver: str, video_start: float, video_len: float, *,
                 track: str, car: str, field: int = 0, day_text: str = "",
                 earlier: Sequence[tuple] = (), day: int = 0, final_place: int = 0) -> list[cm.Scene]:
    """The scenes of the finished video. `video_start` is the raw-recording second the video begins at. `earlier` are the
    driver's races before this one in the same week, oldest first: (track, car, place, field, race day). They give a
    form guide before the start and a comparison at the flag."""
    from dataclasses import replace
    from .raceroom_overlay import on_track_order
    driver, here_now = say_name(driver), track           # spoken names; the raw track name is what `earlier` is matched on
    rng = random.Random(f"{track}|{car}|{day}|{len(log)}|{video_len:.0f}")     # the same race always gives the same scenes
    pts = []
    for raw_t, fr in log:
        t = raw_t - video_start
        fr = type(fr)(fr.track, fr.layout, [replace(d, name=say_name(d.name)) for d in fr.drivers])
        me0_ = fr.by_name(driver) if driver else None
        if me0_ is not None and me0_.laps >= 1:     # the leaderboard's order (the game's place lags at the timing lines);
            fr = type(fr)(fr.track, fr.layout,      # on the first lap the grid can straddle the line, so the game's then
                          [replace(d, place=i + 1) for i, d in enumerate(on_track_order(fr))])
        me = fr.by_name(driver) if driver else None
        if me is not None and 0.0 <= t <= video_len:
            pts.append((t, fr, me))
    if len(pts) < 10:
        return []
    raw: list[tuple[float, str, str, int]] = []          # (video seconds, kind, facts, excite)
    t0, fr0, me0 = pts[0]
    n = field or len(fr0.drivers)
    grid = me0.place

    # the start: the first moment the car is really moving
    start_t = next((t for t, _, me in pts if me.kmh > START_KMH), None)
    woke = next(((t, me) for t, _, me in pts if (me.laps, round(me.lap_distance), round(me.kmh)) != (me0.laps, round(me0.lap_distance), round(me0.kmh))), None)
    if woke and woke[0] > 20.0 and woke[1].kmh > START_KMH:
        start_t = None          # the game's data stood still through the first lap (seen in replays): the start was not seen
    opening = (f"The race is at {_track(track)}, in RaceRoom Racing Experience. {driver} is in the {car}"
               + (f", starting {_place(grid)} of {w(n)} cars" if grid > 0 and n > 1 else "") + "."
               + (f" {day_text}" if day_text else ""))
    raw.append((1.0, "track", opening, 0))
    if start_t is not None and start_t > 12.0:
        raw.append((max(12.0, start_t - 2.0), "start", f"The race gets under way. {driver} goes from {_place(grid)}.", 2))
    if earlier:
        here = [e for e in earlier if e[0] == here_now and e[2] > 0]
        away = [e for e in earlier if e[0] != here_now and e[2] > 0]
        recent = [e for e in earlier if e in here[-2:] or e in away[-1:]][-3:]       # a few that matter, not the whole list
        bits = [f"{_track(t)} in the {c} on race day {w(d)}: {_place(pl)} of {w(fl)}" for t, c, pl, fl, d in recent]
        form = f"{driver}'s earlier races this week: " + "; ".join(bits) + "." if bits else ""
        if here:
            form += f" This is race number {w(len(here) + 1)} at {_track(track)} this week."
        if form:
            if start_t is None or start_t - 2.0 > 30.0:
                raw.append((16.0, "form", form, 0))
            else:
                raw[0] = (1.0, "track", raw[0][2] + " " + form, 0)

    # place changes, held for STABLE_S
    stable, cand, cand_t, stable_fr = me0.place, me0.place, t0, fr0
    held = [(t0, me0.place)]                   # the place held on the road, from when
    met: dict[str, list[tuple[float, str]]] = {}         # rival -> (when, "passed" | "lost to"): what has happened between them
    moves: list[dict] = []

    def history(name: str, t: float) -> str:
        past = met.get(name, [])
        if not past:
            return ""
        when, what = past[-1]
        ago = say_duration(t - when)
        return (f" {driver} passed {name} {ago} ago." if what == "passed" else f" {name} had passed {driver} {ago} ago.")

    for t, fr, me in pts:
        if me.finish_status >= 1:
            break
        if me.place != cand:
            cand, cand_t = me.place, t
        if cand != stable and t - cand_t >= STABLE_S and cand > 0 and stable > 0:
            before = {d.name: d.place for d in stable_fr.drivers}
            now = {d.name: d for d in fr.drivers}
            up = cand < stable
            who = [x for x, p in before.items() if x != me.name and x in now and
                   ((p < stable and now[x].place > cand) if up else (p > stable and 0 < now[x].place < cand))]
            gone = [x for x, p in before.items() if up and p < stable and x not in now]
            facts = f"{driver} {'moves up' if up else 'drops'} from {_place(stable)} to {_place(cand)}"
            if who:
                names = " and ".join(who[:2])
                facts += f", passing {names}" if up else f"; {names} {'get' if len(who) > 1 else 'gets'} by"
            facts += "."
            for x in who[:2]:
                facts += history(x, cand_t)
                if now[x].pit_lane:
                    facts += f" {x} is in the pit lane."
            if gone and not who:
                facts += f" {gone[0]} is out of the race, so no pass was needed."
            big = up and (abs(cand - stable) > 1 or any(cand <= m < stable for m in (1, 3, 5, 10)))
            if up:
                for m, said in ((1, "the lead of the race"), (3, "a podium place"), (5, "the top five"), (10, "the top ten")):
                    if cand <= m < stable:
                        facts += f" That is {said}."
                        break
            for x in who:
                met.setdefault(x, []).append((cand_t, "passed" if up else "lost to"))
            last = moves[-1] if moves else None
            if last and cand_t - last["t1"] < CHAIN_S:              # one story, told once
                last.update(t1=cand_t, facts=f"{last['facts']} Moments later: {facts}", excite=2 if up else 1)
            else:
                moves.append({"t": cand_t, "t1": cand_t, "facts": facts, "excite": 2 if big else 1})
            stable, stable_fr = cand, fr
            held.append((cand_t, cand))
    raw += [(m["t"], "overtake", m["facts"], m["excite"]) for m in moves]
    until = {m["t"]: m["t1"] for m in moves}             # a line's time -> the last place change it tells about

    # fights: close to the car in front or behind for a while, followed as long as they last
    def fights(ahead: bool):
        rival, since, first_gap, wait = "", 0.0, 0.0, FIGHT_HOLD_S
        again: dict[str, float] = {}                      # rival -> when this fight may be brought up again
        last_any = -999.0
        for t, fr, me in pts:
            if me.finish_status >= 1:
                break
            g = me.gap_front if ahead else me.gap_behind
            other = next((d for d in fr.drivers if d.place == me.place + (-1 if ahead else 1)), None)
            if other is None or not 0 < g < CLOSE_S:
                rival = ""
                continue
            if other.name != rival:                       # another car: another fight
                rival, since, first_gap = other.name, t, g
                wait = rng.uniform(FIGHT_HOLD_S, FIGHT_HOLD_S * 2)
            if t - since < wait or t - last_any < 35.0 or t < again.get(rival, 0.0):
                continue
            both = me.gap_behind if ahead else 0.0
            third = next((d for d in fr.drivers if d.place == me.place + 1), None)
            if ahead:
                facts = f"{driver} is right behind {rival}, {say_gap(g)} between them, and has been for {say_duration(t - since)}."
            else:
                facts = f"{rival} is close behind {driver}, {say_gap(g)} back, and has been for {say_duration(t - since)}."
            if first_gap - g > 0.3:
                facts += " The gap is coming down."
            if rival in again:
                facts += " This fight was already talked about earlier and is still going."
            facts += "".join(f" {driver} passed {rival} {say_duration(t - a)} ago." if what == "passed" else
                             f" {rival} passed {driver} {say_duration(t - a)} ago." for a, what in met.get(rival, [])[-1:] if a < t)
            if 0 < both < CLOSE_S and third is not None:
                facts += f" At the same time {third.name} is {say_gap(both)} behind {driver}: three cars together."
            raw.append((t, "battle", facts, 1))
            last_any, again[rival] = t, t + rng.uniform(*SAME_FIGHT_S)
    fights(True)
    fights(False)

    # personal best laps that mean something, and pit stops
    best, laps, in_pit, best_said = -1.0, me0.laps, me0.pit_lane, -999.0
    for t, fr, me in pts:
        if me.laps > laps:
            laps = me.laps
            b = me.best_lap
            if b > 0 and best > 0 and laps >= 2 and b < best - 0.05:
                field_best = min((d.best_lap for d in fr.drivers if d.best_lap > 0), default=b)
                fastest = b <= field_best + 0.001 and len(fr.drivers) > 2
                if fastest or (best - b >= 0.3 and t - best_said > 150.0):
                    raw.append((t + 2.0, "best", f"{driver}'s best lap of the race so far: {lap_words(b)}, {say_gap(best - b)} quicker "
                                                 f"than the best before it."
                                                 + (" Nobody in the race has gone faster." if fastest else ""), 1))
                    best_said = t
            if b > 0:
                best = b if best < 0 else min(best, b)
        if me.pit_lane and not in_pit and t > 30:
            raw.append((t, "pit", f"{driver} comes into the pit lane from {_place(me.place)}.", 1))
        in_pit = me.pit_lane

    # the finish
    fin = next(((t, me) for t, _, me in pts if me.finish_status >= 1 and me.laps >= 1), None)
    if fin is None and final_place > 0:     # replays may never flag the finish: the last lap completed, with the replay's result
        from dataclasses import replace as _rep
        done = [(t, me) for (t, _, me), (_, _, prev) in zip(pts[1:], pts) if me.laps > prev.laps]
        if done and video_len - done[-1][0] < 150.0:
            t_, last = done[-1]
            # far behind where the car was running: the race did not end at the flag (left it, or the file stops early)
            # the place held on the road (the game's own place lags at the timing line)
            ran_place = [pl for tt, pl in held if tt <= t_][-1]
            cut = ran_place > 0 and final_place > ran_place + 2
            fin = (t_, _rep(last, place=final_place, finish_status=1 if not cut else 9))
            if cut:
                ran = last
    if fin:
        t, me = fin
        raw = [s for s in raw if s[0] <= t]        # after the flag cars leave the server (no real place changes), and the
        if me.finish_status == 9:                  # finish is the last word: nothing about the drive back to the pits
            facts = (f"The replay stops here on lap {w(ran.laps + 1)}, with {driver} running {_place(ran_place)}. "
                     f"The results list {driver} {_place(me.place)} of {w(n)}; the flag is not in the replay.")
        elif me.finish_status == 1:
            moved = grid - me.place if grid > 0 else 0
            change = (f", {w(moved)} place{'s' if moved > 1 else ''} better than the start" if moved > 0 else
                      f", {w(-moved)} place{'s' if moved < -1 else ''} down on the start" if moved < 0 else
                      ", exactly where the race began")
            facts = f"{driver} takes the chequered flag in {_place(me.place)} of {w(n)}{change}. The race is over."
            same = [e for e in earlier if e[0] == here_now and e[1] == car and e[2] > 0]
            if same:
                t_, c_, pl, fl, d = same[-1]
                facts += (f" Last time out at {_track(track)} in the {car}, on race day {w(d)}: {_place(pl)} of {w(fl)}, so this is "
                          + ("better." if me.place < pl else "worse." if me.place > pl else "the same result."))
            today = [e for e in earlier if day and e[4] == day and e[2] > 0]
            if today and me.place < min(e[2] for e in today):
                facts += f" The best finish of race day {w(day)} so far."
        else:
            facts = f"{driver}'s race is over, classified {_place(me.place)}."
        raw.append((t, "finish", facts, 2))
        line = [t_ for (t_, _, a), (_, _, b) in zip(pts[1:], pts) if a.laps > b.laps and t_ < t - 20.0]
        if me.finish_status == 1 and len(line) > 1:
            on = next(p for tt, p in reversed(held) if tt <= line[-1])
            raw.append((line[-1] + 1.0, "lastlap", f"This is the last lap of the race, and {driver} is {_place(on)}.", 1))

    raw.sort(key=lambda x: x[0])
    # keep scenes apart; the opening, the start and the finish always stay, and of two others the bigger moment wins
    must = {"track", "form", "start", "finish"}
    weight = {"overtake": 5, "pit": 4, "lastlap": 4, "battle": 2, "best": 1}
    kept: list[tuple[float, str, str, int]] = []
    for s in raw:
        room = rng.uniform(16.0, 36.0) if s[1] in ("battle", "best") else MIN_GAP_S     # let the last moment breathe
        if kept and s[0] - kept[-1][0] < room:
            prev = kept[-1][1]
            if s[1] in must:
                if prev in must:
                    kept.append((kept[-1][0] + MIN_GAP_S, *s[1:]))
                else:
                    kept[-1] = s
            elif prev not in must and s[0] - kept[-1][0] < MIN_GAP_S and weight.get(s[1], 0) > weight.get(prev, 0):
                kept[-1] = s
            elif s[1] == "overtake" and prev not in must:       # two separate moves close together: both belong to the story
                t_, k_, f_, e_ = kept[-1]
                kept[-1] = (t_, k_, f"{f_} Moments later: {s[2]}", max(e_, s[3]))
                until[t_] = until.get(s[0], s[0])
            continue
        kept.append(s)

    # something about the race in the quiet stretches: another subject each time, never on a fixed beat
    around = _Field(pts, grid, driver, start_t)
    out = list(kept)
    end = fin[0] if fin else video_len
    edges = [x[0] for x in kept] + [end]
    for a, b in zip(edges, edges[1:]):
        t = a + rng.uniform(*QUIET_S)
        while t < b - 20.0:
            me = around.at(t)[2]
            if (t > start_t + 20.0) if start_t is not None else me.laps >= 1:   # start not seen: from lap two on
                out.append((t, "status", around.something(t, rng)[1], 0))
            t += rng.uniform(*QUIET_S)
    out.sort(key=lambda x: x[0])

    scenes: list[cm.Scene] = []
    told, wants = grid, []                                   # the place the listener last heard about
    for i, (t, kind, facts, ex) in enumerate(out):
        nxt = out[i + 1][0] if i + 1 < len(out) else video_len
        slot = round(min(MAX_SLOT if kind != "finish" else 18.0, nxt - t - 0.5), 1)
        if slot < 3.0:
            continue
        place = [p for tt, p in held if tt <= until.get(t, t)][-1]
        if kind == "overtake":                               # a place won or lost in a moment that had no line of its own
            was = ([p for tt, p in held if tt < t] or [told])[-1]
            if was != told and told > 0:
                facts += f" Not mentioned yet: before this {driver} had already gone from {_place(told)} to {_place(was)}."
        elif kind in ("battle", "best", "status") and place != told and told > 0:
            facts += f" Not mentioned yet: {driver} has gone from {_place(told)} to {_place(place)} since the last place that was named."
        if kind not in ("track", "form"):
            told = place
        want = _length(kind, ex, wants, rng)
        wants.append(want)
        scenes.append(cm.Scene(id=len(scenes) + 1, t=round(t, 1), slot=slot, kind=kind, facts=facts, excite=ex, want=want))
    return scenes


# Every video gets another temperament, way in and way out, in turn, so two videos in a row never share all three.
MOODS = ("dry and observant, with a quiet sense of humour; understate things",
         "warm and chatty, like watching with a friend who knows the sport",
         "quick and wound up, in short bursts, always a little ahead of the action",
         "a storyteller: patient, setting up what might happen and paying it off later",
         "sharp and analytical, interested in why a move worked, plain-spoken when it did")
WAYS_IN = ("Open on the job ahead (the grid place and the cars in front), and only then say where we are.",
           "Open with the track, in one calm sentence, before naming the driver.",
           "Open with the driver and the car, as if carrying on a conversation.",
           "Open with a short question about the day, then answer it with the facts.")
WAYS_OUT = ("At the finish, give the result first and end on what changed since the start.",
            "At the finish, look back at one moment you called earlier before giving the result.",
            "At the finish, be brief: the flag, the place, one honest verdict.")


def mood_for(take: int) -> str:
    """The temperament of the `take`-th video. The three lists have different lengths, so the combinations take long to repeat."""
    return f"be {MOODS[take % len(MOODS)]}; but let go and be thrilled when something truly big happens. {WAYS_IN[take % len(WAYS_IN)]} {WAYS_OUT[take % len(WAYS_OUT)]}"


def recent_lines(root: Path, but: Path, videos: int = 4) -> tuple[list[str], int]:
    """What was said in the last few videos (oldest first), and how many videos have been voiced before this one."""
    files = sorted((f for f in root.glob("*/script.json") if f.parent.resolve() != but.resolve()), key=lambda f: f.stat().st_mtime)
    said: list[str] = []
    for f in files[-videos:]:
        try:
            said += [str(v) for v in json.loads(f.read_text(encoding="utf-8"))["lines"].values()]
        except (OSError, ValueError, KeyError, AttributeError):
            continue
    return said, len(files)


def save_log(log: Sequence[tuple[float, object]], workdir: Path, **about) -> Path:
    """The telemetry the scenes are made from, kept (about a megabyte) so a race's scenes can be planned again without
    playing its replay. `about` holds the other arguments of `build_scenes`."""
    from dataclasses import asdict
    workdir.mkdir(parents=True, exist_ok=True)
    p = workdir / "telemetry.json.gz"
    rows = [[t, fr.track, fr.layout, [list(asdict(d).values()) for d in fr.drivers]] for t, fr in log]
    with gzip.open(p, "wt", encoding="utf-8") as f:
        json.dump({"about": about, "log": rows}, f, ensure_ascii=False)
    return p


def load_log(workdir: Path) -> tuple[list[tuple[float, object]], dict]:
    from .raceroom_telemetry import DriverTelemetry, TelemetryFrame
    with gzip.open(workdir / "telemetry.json.gz", "rt", encoding="utf-8") as f:
        d = json.load(f)
    return [(t, TelemetryFrame(tr, la, [DriverTelemetry(*x) for x in ds])) for t, tr, la, ds in d["log"]], d["about"]


def save_scenes(video: str, scenes: list[cm.Scene], workdir: Path) -> Path:
    """The scenes, kept with the video's name, so a script can be written for them later (`raceroom voice VIDEO`)."""
    workdir.mkdir(parents=True, exist_ok=True)
    p = workdir / "scenes.json"
    p.write_text(json.dumps({"video": video, "scenes": cm.scenes_to_json(scenes)}, indent=1, ensure_ascii=False),
                 encoding="utf-8")
    return p


def load_scenes(workdir: Path) -> tuple[str, list[cm.Scene]]:
    d = json.loads((workdir / "scenes.json").read_text(encoding="utf-8"))
    return d["video"], [cm.Scene(**s) for s in d["scenes"]]


def add_commentary(video: str, scenes: list[cm.Scene], ccfg, engine: str, workdir: Path,
                   say: Callable[[str], None] = print, client=None, lines: dict | None = None, voice: str = "") -> Optional[str]:
    """Write the script (Claude; or take `lines`, one per scene id, written elsewhere), voice it (`engine`), level it, and
    mix it into `video` in place (the picture is copied, only the sound is made again). Returns the script file, or None
    when there was nothing to say."""
    from . import compose, tts
    if not scenes:
        say("commentary: no scenes (the driver was not in the telemetry)")
        return None
    save_scenes(video, scenes, workdir)
    c = ccfg.model_copy(update={"tts_engine": engine, "enabled": True, **({"voice": voice} if voice else {})})
    if lines is None:
        say(f"commentary: writing {len(scenes)} scenes")
        recent, take = recent_lines(workdir.parent, workdir)
        lines = cm.generate_script(scenes, c, client=client, recent=recent, mood=mood_for(take))
    else:
        lines = {int(k): str(v).strip() for k, v in lines.items()}
        errs = cm.validate(lines, scenes, c)
        if errs:
            raise ValueError("the script breaks the rules: " + "; ".join(errs[:8]))
    script = workdir / "script.json"
    script.write_text(json.dumps({"scenes": cm.scenes_to_json(scenes), "lines": {str(k): v for k, v in lines.items()}},
                                 indent=1, ensure_ascii=False), encoding="utf-8")
    say(f"commentary: {len(lines)} lines written; voicing with {engine}")
    tts.MIN_FREE_GB = min(tts.MIN_FREE_GB, 2.5)    # the game is closed by now; Chatterbox ran fine with 3.3 GB free (2026-11-17)
    total = compose.probe_duration(video)
    t = time.monotonic()
    shown = [0.0]

    def prog(i, n):
        if time.monotonic() - shown[0] > 30:
            shown[0] = time.monotonic()
            say(f"commentary: voiced {i}/{n}")
    wav = cm.render_track(scenes, lines, c, 0.0, total, str(workdir / "commentary.wav"), str(workdir / "tts"), progress=prog)
    if c.level_voice:
        wav = compose.level_voice(wav, str(workdir / "commentary_leveled.wav"), c.voice_target_lufs)
    say(f"commentary: voiced in {round((time.monotonic() - t) / 60)} min; mixing into the video")
    tmp = str(Path(video).with_name(Path(video).stem + ".voiced.mp4"))
    compose.mux_commentary(video, wav, tmp, 0.0, c.duck_db, voice_gain_db=c.voice_gain_db)
    Path(tmp).replace(video)
    shutil.rmtree(workdir / "tts", ignore_errors=True)
    return str(script)
