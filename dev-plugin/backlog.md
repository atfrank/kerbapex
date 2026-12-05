# Improvement backlog

Rounds pick the top unticked item. Dashboards first. Tick an item when done and add what you learnt.

## Dashboards: more dynamic and stunning (StintRadio `/` and `/race`, DriverDirector panel)
- [x] **Native overlay window with a truly see-through background** (`--engine native`, or the control panel's tick box): built and tested off-screen.
- [x] **Try the native overlay over the real game, then decide the default.** Seen over RaceRoom (see-through, click-through, on top); the user chose to keep it, and `native` is now the default (`--engine edge` keeps the browser window). Still to do: check CPU use and drag in edit mode during a real race; the panel's tick box is not remembered between runs.
- [x] Animated track map (on `/race`; `/` not done): car position (and the cars around, by name) on a drawn track outline learnt from the lap's x/z, with the reference line and braking zones lit as you approach them.
- [ ] Live lap trace overlay: speed, brake and throttle against the reference over lap distance, with the delta as a filled area, scrolling as you drive.
- [ ] Smooth motion: ease numbers and bars between updates (requestAnimationFrame interpolation), count-up digits, no jumps at 1 Hz.
- [ ] Sector strip polish: purple / green / yellow sector colours (session best / personal best / slower) alongside up/down, with the sector time.
- [ ] Tyre and brake temperature heat tiles with a trend arrow and a one-line verdict.
- [ ] Fuel and tyre strategy graph: projected fuel and wear to the flag with the pit window shaded, updating each lap.
- [ ] Race timeline: position over laps as a bump chart, with pit stops and the engineer's calls as markers.
- [ ] Session recap screen at the chequered flag: best corners, biggest losses, tips and experiment results, kept on screen (last data stays).
- [ ] Themes (dark, high-contrast, daylight for a laptop in the sun), a layout that adapts to phone, tablet, laptop and 21:9; cards can be hidden.
- [ ] A big-text mode readable at a glance on a second screen.
- [ ] Track map: colour the line by where this lap gains or loses against the reference; the same map on the `/` page.

## Completeness
- [ ] First-run wizard: detect the game, check Enable Plugins, test the microphone and the voice, one button each.
- [ ] A visible status of every dependency (game data, ElevenLabs key, Claude CLI, ffmpeg) with the fix next to each red item.
- [ ] Per-track corner names and notes for the common RaceRoom and LMU tracks.
- [ ] More cars/classes data for the pit strategy (fuel tank, typical stop time) so fewer "not known" answers.
- [ ] Session history page: list recordings, replay a lap, compare two laps.
- [ ] Export a session summary (markdown / PDF) after a race.

- [x] **Other cars' lap times for the engineer** (asked on the radio): each car's last and best lap and every class's fastest lap in the facts, plus a `times` lookup. improve/20261205-133841-auto1
- [x] **"Car closing from behind" only when it is true** (asked on the radio): another class, really behind on track, within a stated gap (3 s, `RaceWatch.traffic_gap`) and gaining steadily, quicker lap over lap when both lap times are known; the call says class, place and gap. improve/20261205-134558-auto1
- [x] **Race start fuel from qualifying** (asked on the radio): litres per clean qualifying lap (practice / warm-up until qualifying has one), and the fuel to start the race with = race laps (timed: minutes over the best clean lap, rounded up) plus one lap in hand, rounded up to whole litres. Said once at the race start (before lap one is done), in the facts, from a race length named in the question, and as a `start_fuel` lookup. improve/20261205-135059-auto1
- [x] **More natural-sounding engineer voice, smoother pacing** (asked on the radio): ElevenLabs sentences are built from separately cached phrases, which were butted together as raw mp3 bytes (uneven gaps, clicks, no breath after the name). Now (`natural_pacing`, on by default, "Natural voice pacing" in the panel) each phrase's own leading and trailing silence is trimmed, faded 15 ms at both ends, and followed by a pause from its punctuation (0.12 s after the name or a comma, 0.24 s after a full stop, 0.30 s after ? or !). No new paid calls: the phrase cache is unchanged; only the finished clip gets a new cache name. If ffmpeg fails, the old plain join is used and pacing is switched off for the session (`Radio.pacing_error`, not shown as a voice problem). improve/20261205-135750-auto1
- [x] **Sectors and corners lost to the class leader** (asked on the radio): `leadergap.py`. Sectors from the game's timing (each car's cumulative sector times, best lap against best lap and last against last); corners from the class leader's recorded lap against the driver's fastest lap this session, each corner timed from its entry to the next corner's entry. Given to the engineer when the question mentions the leader, P1, sectors or splits, and as a `leader` lookup. improve/20261205-140454-auto1
- [ ] Leader comparison, next: corners against the leader in RaceRoom (no telemetry for other cars: could be estimated from the 1 Hz lap distance of the leader, a few tenths of error per corner); show the sector gaps to the leader on `/race`; a short call after each lap ("two tenths down in sector two, mostly turn five").
- [ ] Engineer voice intonation, next steps: ElevenLabs request stitching (`previous_text` / `next_text`) would make each phrase sound like part of the sentence, but it ties a phrase to its context, so the phrase cache (and its savings) would have to change; decide with the user. The Windows and Chatterbox voices speak whole sentences, so they are not joined; SSML `<break>`/`<prosody>` for the Windows voice is not done.
- [ ] Show the start fuel on `/race` and the native overlay before the start, and remember the qualifying rate on disk (it is in memory only: a restart of StintRadio between qualifying and the race loses it).
- [ ] Make the start-fuel margin a setting (one lap now), and maybe a percent for long races.
- [ ] Make the traffic gap (`traffic_gap`, 3 s) a setting, and show the incoming car on `/race` (and the native overlay) as well as on the radio.
- [ ] Show the field's lap times on `/race` (a small class table: place, name, last, best, gap to your best), and a call when a rival in class sets a new class best.

## Reliability
- [ ] Settings validation with a clear on-page error when `settings.json` cannot be read (no silent defaults).
- [ ] Soak test: replay a long recording through the engineer and check memory and CPU stay flat.
- [ ] A packaged-build smoke test in `kdev round check` (build with PyInstaller, start the exe on a spare port).
- [ ] Test the Claude plugin's `sr start` against the packaged build.
- [ ] `kdev round check` run from inside a worktree finds no `.venv` (ROOT is the worktree) and falls back to a Python without the packages, so every check fails until a venv is made there. Decide: reuse the main checkout's venv, or have `round start` make one.
- [ ] Check the track map on a real LMU session: LMU's reader has no `TURN_SIGN`, so the map assumes x right, z up and could be drawn mirrored; add a `TURN_SIGN` once checked against a known corner, as RaceRoom's was.

## Learnt
- Track map (improve/20261101-115120-auto1): the game gives other cars' lap distance, not position, so the outline is resampled evenly by distance and every car is placed from distance alone. Other cars update at 1 Hz, so the page dead-reckons them between readings.
- LMU's `race_snapshot` had no driver `name`, though `race_view`, `_neighbours` and the battle code read it: by reading the code, `/api/race` would raise a KeyError once a snapshot exists. Fixed by adding the name; not run against the game. It also lacks `speed`, which `recorder.py` reads for its car rows: not looked into.
- `/race` grid: a hidden flags or sector row shifted the rows and gave the radio calls a full share of the height. The rows are now fixed.
- `dev-plugin/scripts/mock_race.py` drives the real `LiveService` over a made-up track and takes headless screenshots, for looking at the race page without the game. It only feeds `/race` and its two APIs.
- Native overlay (improve/20261101-153205-auto1): GDI+ through ctypes draws anti-aliased paths into a premultiplied DIB section, which `UpdateLayeredWindow` takes as it is, with no extra package. A 640x420 frame took about 3 ms here (made-up data, no window update), since what never moves is drawn once and copied. Text goes through paths, so it has an outline but no font fallback: draw symbols such as the chips' arrows as shapes. `GdipSaveImageToFile` failed with status 10 (cause not found), so PNGs are written by a small encoder instead. A fully clear pixel of a layered window lets the mouse through, so edit mode lays a faint sheet over the whole window.
- `dev-plugin/scripts/overlay_preview.py OUT_DIR` renders the native overlay over dark, bright and busy backdrops to PNG, with no window. Unlike the Edge page, the native window does not remember the track between runs (no localStorage): it fetches it again on start.

- Field lap times (improve/20261205-133841-auto1): both readers' `race_snapshot` cars now carry `last` and `best` (seconds; -1 or 0 = none). LMU reads `mLastLapTime` / `mBestLapTime` from the scoring records, the same fields `standings()` already read. RaceRoom has no whole-lap field per driver: the lap is the last of the cumulative `sector_time_previous_self[3]` / `sector_time_best_self[3]`, which DriverDirector's `raceroom_telemetry` measured in game at 200/212 from its record start; StintRadio's records start 4 bytes later (`DRIVERS_AT` 2012, name at 0), so they are 196/208 here. Only checked with made-up frames and snapshots, not in a live race. They are optional keys (not in `contract.CAR_KEYS`), so other adapters keep working and simply give no times. `ask.facts` lists only the driver's class (the leader plus the cars around, 12 at most) and each other class's best, to keep the prompt short.
- Traffic call (improve/20261205-134558-auto1): the old check compared two readings one second apart and fired at "15 s to catch" within 450 m, so one noisy second (or a car leaving the pits) could set it off, and the seconds it said were time-to-catch, not the gap. Now: at least four readings over 3 s, none growing by over a metre, closing at 2 m/s or more; a gap change of over 150 m/s between readings (pit exit, the line, a reset) starts the history over; the gap in seconds is metres over their speed (ours from our lap distance, plus the closing rate); classes are compared trimmed and case-blind, an empty class never counts; a car beside us (under 10 m), more than half a lap back, in the pits, finished or without a place is left out. Only checked with made-up snapshots, not in a live multiclass race.
- Start fuel (improve/20261205-135059-auto1): `RaceWatch` only measured fuel in the race and is made new for every session, so the qualifying rate lives in `startfuel.QualiFuel` on the service, kept per track and car across sessions. A lap counts only when the lap number went up by one, no pit lane was seen in it, fuel dropped (by under half the tank) and it is within 107 % of the best clean lap, so out-laps, in-laps, refuels and cool-down laps are left out. The session kind comes from `session_info` (both readers map it to 0-3), since RaceRoom's snapshot `session` is only race / not race. The race length at the start comes from `_race_info()` (laps, or minutes). Only checked with made-up snapshots; not seen in a real qualifying-then-race weekend, and LMU's grid (is the player's `mTotalLaps` 0 and the snapshot readable before the start?) is not measured.
- Voice pacing (improve/20261205-135750-auto1): a join of two 0.5 s tones with 0.4 s of silence either side (made with ffmpeg 9.0.2 as mp3) came out at 1.36 s instead of 2.6 s: `silenceremove` at -45 dB, with `areverse` either side for the tail, trims mp3 padding too. Inputs are read with `-f mp3` because the cached phrases are `mp3_44100_128`; the joined wav goes through `radio_filter` as before. Not heard with a real ElevenLabs voice, and the pause lengths are a first guess to tune by ear.
- Leader comparison (improve/20261205-140454-auto1): snapshot cars now carry `sec_last` / `sec_best` ([end of S1, end of S2, lap], cumulative). RaceRoom: the two `<3f>` arrays that end at the record's `lap_prev` (196) and `lap_best` (208), the same measured arrays the field lap times use. LMU: rFactor 2's `mLastSector1/2` + `mLastLapTime` and `mBestSector1/2` + `mBestLapTime`, read by name from the game's header and [] if a name is missing; not read in a live session, and whether LMU's best sectors are all from the best lap (or each sector's best) is not known. Corner by corner needs the leader's recorded lap, which only exists in LMU races with `reference = leader` (the default) once the leader has done a clean lap: RaceRoom gets sectors only, and says so. Only checked with made-up snapshots and laps.

## Done
(rounds move items here with the branch name)
- Animated track map: improve/20261101-115120-auto1
- Native overlay engine (the default): improve/20261101-153205-auto1
- Other cars' lap times for the engineer: improve/20261205-133841-auto1
- Traffic call only when a faster class car is really closing: improve/20261205-134558-auto1
- Race start fuel from the qualifying fuel rate: improve/20261205-135059-auto1
- Natural engineer voice pacing (trimmed, faded, paused phrase joins): improve/20261205-135750-auto1
- Sectors and corners lost to the class leader: improve/20261205-140454-auto1
