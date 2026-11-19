"""Live commentary for a RaceRoom video, from the telemetry logged while the first pass played.

The log is (seconds into the raw recording, TelemetryFrame) about once a second. From it come the scenes (what happens when,
with the facts the narrator may use, said the way people speak), the same Scene objects the LMU commentary uses, so the
script is written by `commentary.generate_script` and voiced by `commentary.render_track` (Chatterbox for these videos).
Times in the scenes are seconds into the finished video."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import commentary as cm
from .phrasing import say_duration, say_gap, w
from .speech import _ordinal

START_KMH = 60.0          # the driver's car above this speed for the first time: the race is under way
STABLE_S = 4.0            # a place must hold this long to count (no flicker while two cars cross the line)
MIN_GAP_S = 7.0           # seconds between two scenes
CLOSE_S = 1.0             # a gap under this is a fight
FIGHT_HOLD_S = 8.0        # ...that lasts at least this long
QUIET_S = 70.0            # a status update after this long without anything to say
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


def _first(name: str) -> str:
    return name.strip()


def build_scenes(log: Sequence[tuple[float, object]], driver: str, video_start: float, video_len: float, *,
                 track: str, car: str, field: int = 0, day_text: str = "",
                 earlier: Sequence[tuple] = (), day: int = 0, final_place: int = 0) -> list[cm.Scene]:
    """The scenes of the finished video. `video_start` is the raw-recording second the video begins at. `earlier` are the
    driver's races before this one in the same week, oldest first: (track, car, place, field, race day). They give a
    form guide before the start and a comparison at the flag."""
    from dataclasses import replace
    from .raceroom_overlay import on_track_order
    pts = []
    for raw_t, fr in log:
        t = raw_t - video_start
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
    opening = (f"Welcome to {track} in RaceRoom Racing Experience. {driver} is in the {car}"
               + (f", starting {_place(grid)} of {w(n)} cars" if grid > 0 and n > 1 else "") + "."
               + (f" {day_text}" if day_text else ""))
    raw.append((1.0, "track", opening, 0))
    if start_t is not None and start_t > 12.0:
        raw.append((max(12.0, start_t - 2.0), "start", f"The race gets under way. {driver} goes from {_place(grid)}.", 2))
    if earlier:
        recent = list(earlier)[-5:]
        bits = [f"{t} in the {c} on race day {w(d)}: {_place(pl)} of {w(fl)}" for t, c, pl, fl, d in recent if pl > 0]
        form = f"{driver}'s earlier races this week: " + "; ".join(bits) + "." if bits else ""
        here = [e for e in earlier if e[0] == track and e[2] > 0]
        if here:
            form += f" This is race number {w(len(here) + 1)} at {track} this week."
        if form:
            if start_t is None or start_t - 2.0 > 30.0:
                raw.append((16.0, "form", form, 0))
            else:
                raw[0] = (1.0, "track", raw[0][2] + " " + form, 0)

    # place changes, held for STABLE_S
    stable, cand, cand_t, stable_fr = me0.place, me0.place, t0, fr0
    held = [(t0, me0.place)]                   # the place held on the road, from when
    for t, fr, me in pts:
        if me.finish_status >= 1:
            break
        if me.place != cand:
            cand, cand_t = me.place, t
        if cand != stable and t - cand_t >= STABLE_S and cand > 0 and stable > 0:
            before = {d.name: d.place for d in stable_fr.drivers}
            now = {d.name: d.place for d in fr.drivers}
            if cand < stable:
                passed = [x for x, p in before.items() if p < stable and now.get(x, 0) > cand and x != me.name]
                who = f", passing {' and '.join(passed[:2])}" if passed else ""
                facts = f"{driver} moves up from {_place(stable)} to {_place(cand)}{who}."
                raw.append((cand_t, "overtake", facts, 1))
            else:
                by = [x for x, p in before.items() if p > stable and 0 < now.get(x, 0) < cand and x != me.name]
                who = f"; {' and '.join(by[:2])} {'get' if len(by) > 1 else 'gets'} by" if by else ""
                facts = f"{driver} drops from {_place(stable)} to {_place(cand)}{who}."
                raw.append((cand_t, "overtake", facts, 1))
            stable, stable_fr = cand, fr
            held.append((cand_t, cand))

    # fights: close to the car in front or behind for a while
    def fights(get_gap, ahead: bool):
        since, last_said = None, -999.0
        for t, fr, me in pts:
            g = get_gap(me)
            if me.finish_status >= 1:
                break
            if 0 < g < CLOSE_S:
                since = t if since is None else since
                if t - since >= FIGHT_HOLD_S and t - last_said > 60.0:
                    other = next((d for d in fr.drivers if d.place == me.place + (-1 if ahead else 1)), None)
                    if other is None:
                        continue
                    if ahead:
                        facts = (f"{driver} in {_place(me.place)} is right behind {other.name}, "
                                 f"{say_gap(g)} between them, and has been for {say_duration(t - since)}.")
                    else:
                        facts = (f"{other.name} is all over the back of {driver}, {say_gap(g)} behind, "
                                 f"with {driver} defending {_place(me.place)}.")
                    raw.append((t, "battle", facts, 1))
                    last_said = t
            else:
                since = None
    fights(lambda me: me.gap_front, True)
    fights(lambda me: me.gap_behind, False)

    # personal best laps and pit stops
    best, laps, in_pit = -1.0, me0.laps, me0.pit_lane
    for t, fr, me in pts:
        if me.laps > laps:
            laps = me.laps
            b = me.best_lap
            if b > 0 and (best < 0 or b < best - 0.05) and laps >= 2:
                raw.append((t + 2.0, "best", f"{driver} sets a new personal best lap: {lap_words(b)}. "
                                             f"{_place(me.place).capitalize()} place, lap {w(laps + 1)} begins.", 1))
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
        raw = [s if not (s[1] == "pit" and s[0] > t) else (s[0], s[1], f"{driver} comes into the pit lane.", s[3])
               for s in raw if not (s[1] in ("overtake", "battle") and s[0] > t)]   # after the flag cars leave the
        if me.finish_status == 9:                                                     # server: no real place changes
            facts = (f"The replay stops here on lap {w(ran.laps + 1)}, with {driver} running {_place(ran_place)}. "
                     f"The results list {driver} {_place(me.place)} of {w(n)}; the flag is not in the replay.")
        elif me.finish_status == 1:
            moved = grid - me.place if grid > 0 else 0
            change = (f", {w(moved)} place{'s' if moved > 1 else ''} better than the start" if moved > 0 else
                      f", {w(-moved)} place{'s' if moved < -1 else ''} down on the start" if moved < 0 else
                      ", exactly where the race began")
            facts = f"{driver} takes the chequered flag in {_place(me.place)} of {w(n)}{change}. The race is over."
            same = [e for e in earlier if e[0] == track and e[1] == car and e[2] > 0]
            if same:
                t_, c_, pl, fl, d = same[-1]
                facts += (f" Last time out at {track} in the {car}, on race day {w(d)}: {_place(pl)} of {w(fl)}, so this is "
                          + ("better." if me.place < pl else "worse." if me.place > pl else "the same result."))
            today = [e for e in earlier if day and e[4] == day and e[2] > 0]
            if today and me.place < min(e[2] for e in today):
                facts += f" The best finish of race day {w(day)} so far."
        else:
            facts = f"{driver}'s race is over, classified {_place(me.place)}."
        raw.append((t, "finish", facts, 2))

    raw.sort(key=lambda x: x[0])
    # keep scenes apart; the opening, the start and the finish always stay
    must = {"track", "form", "start", "finish"}
    kept: list[tuple[float, str, str, int]] = []
    for s in raw:
        if kept and s[0] - kept[-1][0] < MIN_GAP_S:
            if s[1] in must and kept[-1][1] not in must:
                kept[-1] = s
            elif s[1] in must:
                kept.append((kept[-1][0] + MIN_GAP_S, *s[1:]))
            continue
        kept.append(s)

    # status updates in the quiet stretches
    out = list(kept)
    end = fin[0] if fin else video_len
    edges = [x[0] for x in kept] + [end]
    for a, b in zip(edges, edges[1:]):
        t = a + QUIET_S
        while t < b - 20.0:
            near = min(pts, key=lambda p: abs(p[0] - t))
            _, fr, me = near
            if (t > start_t) if start_t is not None else me.laps >= 1:   # start not seen: from lap two on
                bits = [f"Lap {w(me.laps + 1)}, {driver} running {_place(me.place)}."]
                ahead = next((d for d in fr.drivers if d.place == me.place - 1), None)
                behind = next((d for d in fr.drivers if d.place == me.place + 1), None)
                if ahead and me.gap_front > 0:
                    bits.append(f"{ahead.name} is {say_gap(me.gap_front)} up the road.")
                if behind and me.gap_behind > 0:
                    bits.append(f"{behind.name} follows, {say_gap(me.gap_behind)} back.")
                out.append((t, "status", " ".join(bits), 0))
            t += QUIET_S
    out.sort(key=lambda x: x[0])

    scenes = []
    for i, (t, kind, facts, ex) in enumerate(out):
        nxt = out[i + 1][0] if i + 1 < len(out) else video_len
        slot = round(min(MAX_SLOT if kind != "finish" else 18.0, nxt - t - 0.5), 1)
        if slot < 3.0:
            continue
        scenes.append(cm.Scene(id=len(scenes) + 1, t=round(t, 1), slot=slot, kind=kind, facts=facts, excite=ex))
    return scenes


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
                   say: Callable[[str], None] = print, client=None, lines: dict | None = None) -> Optional[str]:
    """Write the script (Claude; or take `lines`, one per scene id, written elsewhere), voice it (`engine`), level it, and
    mix it into `video` in place (the picture is copied, only the sound is made again). Returns the script file, or None
    when there was nothing to say."""
    from . import compose, tts
    if not scenes:
        say("commentary: no scenes (the driver was not in the telemetry)")
        return None
    save_scenes(video, scenes, workdir)
    c = ccfg.model_copy(update={"tts_engine": engine, "enabled": True})
    if lines is None:
        say(f"commentary: writing {len(scenes)} scenes")
        lines = cm.generate_script(scenes, c, client=client)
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
