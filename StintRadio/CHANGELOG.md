# Changelog

## Unreleased

- **The engineer has a name** (`live.engineer_name`, blank by default): it knows it as its own and does not call you by it. `live.driver_name` is yours.
- **Kokoro, a free voice made on this PC** (`voice_engine` or `radio_engine` `kokoro`; `kokoro_setup.py`, `kokoro_server.py`): `python -m stintradio kokoro install` puts it in an environment of its own in the data folder (about 0.5 GB). It speaks the countdowns and the engineer's sentences with no account and nothing sent anywhere. `live.kokoro_voice`, `kokoro_speed` and `kokoro_threads` set how. Push-to-talk questions are still transcribed by ElevenLabs.
- **A new setup after practice or qualifying** (LMU, `live.setup_after_runs`, on by default; `setuplab.py`): each lap's tyre tread temperatures, pressures, brake temperatures and fuel and virtual-energy use are collected; when the run ends (the session changes, or 45 seconds out of the car) or you say "update my setup", Claude proposes a few small changes, checked here (adjustable settings only, at most two clicks, at most four changes, mirrored in a symmetric setup), written to a new file beside yours (`<name>-SR1.svm`, yours is not touched) and said on the radio. Load it in the garage.
- **Ask about the car**: damage, punctures, lost parts, overheating, tyre compound, temperatures and pressures, brake temperatures, virtual energy and the battery (LMU) are in the engineer's facts.

- **Pit plan by radio** (`pitmenu.py`): say "set the next stop to forty litres, mediums, all four", "fuel to the end, fronts only", "box on lap 32, two stops" or "read back the pit menu". The engineer works fuel given as laps, "to the end" or "full" into litres (kept within the tank), keeps the plan (a later call changes only what it names) and reads it back. **In Le Mans Ultimate the engineer sets the pit menu** (`live.pit_menu_write`): virtual energy level from the litres, tyres for all four or per wheel, the way the game's own menu screens do it, then reads it back (tested live 2026-12-05). RaceRoom's memory is read-only, so there the engineer asks you to set it and says which menu ticks (fuel, front, rear tyres) still differ from the plan.
- **Ask the engineer what times the others are doing**: each car's last and best lap and the fastest lap in every class (from the game's timing, LMU and RaceRoom) are now in the engineer's facts, with your gap to the class best and to each car near you; the `times` lookup lists a whole class (`fieldtimes.py`).
- **Lap plan** (`live.lap_plan`, on by default): the engineer gives one plan at the start of each lap ("for the upcoming lap, try ...", up to three things: repeated habits first, then the costliest corners) instead of coaching corner by corner.
- **Cheaper voice**: sentences are spoken from cached phrases (the driver's name, each sentence), so only new phrases are paid for. When ElevenLabs refuses for credits, it is not asked again for five minutes and the line is shown on the overlay.
- **One data folder**: `STINTRADIO_DATA` or a `data_dir.txt` beside the package pins where settings, laps and history live, whoever starts StintRadio.
- **Videos: the overlay and the engineer were stale for the first minutes.** A recording holds qualifying before the race and the race starts on a grid behind the line, so the first lap mapped to the wrong moment. The race is now picked out of the recording and the grid counted as metres behind the line. A replay reports no cars while its records are filled, so cars are found by name. Until the replay shows its cars, the overlay draws nothing (no "last data" glass).
- **The game is turned down while the engineer speaks** (`ducking.py`, setting `live.duck_game_db`, 9 dB; 0 = off): only the game's own volume in Windows' mixer, put back a moment after the last word, and mended at the next start if a crash left it low. Videos get the same, so the voice is clear.
- **Videos show the native overlay**: the picture the overlay window draws (`/overlay_native`, painted by StintRadio, shown in OBS as a browser source) instead of the web page's older look.
- **Videos: no cockpit in the box of other views.** The first camera key of the second pass was lost while the replay loaded and the End key does nothing until an external camera is on; the opening camera is now set again once the replay runs, and End is preceded by Page Down when needed.
- **Videos with the KerbApex overlay and the engineer**: Studio replays the recording KerbApex made while you drove a race, in step with the game's replay (`sessionreplay.py`), as a second StintRadio (port 6421) that saves nothing. Its overlay is an OBS source in the video and its engineer is heard on it. The main picture is always the cockpit view from inside the car. `python -m stintradio studio list | make | last`.

- **Studio** tab in the control panel: pick a RaceRoom replay and make the video (DriverDirector), stop it, and upload it as a private YouTube draft. Runs from the source download.
- DriverDirector's standard RaceRoom video is two passes (cockpit main picture, other views in a box). Test data and examples use neutral names; the driver is a setting.

- **Sim adapters**: the boundary between a sim and KerbApex is now an explicit, versioned data contract (`stintradio/sims`). RaceRoom and
  Le Mans Ultimate are adapters; a new sim is one adapter file dropped in `%APPDATA%\StintRadio\adapters` (or a pip package with a
  `stintradio.sims` entry point). Features switch on by what an adapter provides. `python -m stintradio.sims list | check | new | contract`,
  a no-game `demo` sim, and a "Supported sims" button in the panel. See `docs/ADAPTERS.md`.

- Overlay: a native window with a truly see-through background (`--engine native`, or the tick box in the control panel), beside the Edge window, which stays the default.

- Control panel: Overlay tab (shape, size, corner, theme, border, opacity, window) and Tools tab (suggestions, force-feedback advice,
  lap import, setup check, sound check, improvement rounds). The overlay windows follow a layout and opacity set from the panel.

- The engineer knows the pit lane and new sessions: no corner coaching or debrief for laps through the pits, a fresh start for every new
  session, and a short briefing before each session made from your earlier runs (the lap to beat and the corners to work on), said as
  advice for laps you have not driven yet. `live.briefing` turns it off.

## 1.0.0-rc.2 (2026-11-02)

- **KerbApex** is the name of the whole: the control panel is `KerbApex.exe`, the engine and overlay `StintRadio.exe`; the installer is `KerbApex-Setup`.
- Native see-through overlay (the default; the browser overlay stays as `--engine edge`): track map with the cars around you, delta, sector
  chips, the next turn (number, distance, what it is like, gear) and the three corners to work on, in any shape, size and corner.
- The engineer knows the pit lane and new sessions, and briefs you before each one from your earlier runs.
- Control panel: one StintRadio + engineer, Overlay, Settings, Tools and Logs tabs; Clear stray overlays and Reset everything; a check
  of your whole setup; only one copy of the engine, overlay and panel can run, and nothing the panel starts opens a terminal window.
- The KerbApex mark and the border are separate options (mark on, border off by default).

## 1.0.0-rc.1 (2026-11-01)

First release candidate for distribution.

- RaceRoom Racing Experience and Le Mans Ultimate support.
- Engineer radio: lap debrief, one focus corner, habit coaching, braking countdowns, shift cues, in your own ElevenLabs voice.
- Quiet after the first laps (`live.coach_laps`), and "nailed it" calls when a corner matches the reference.
- Races: the reference is the fastest lap by anyone, updated live.
- Race craft: driver names, battle calls, where time is lost to the car ahead (segment timing).
- Pit strategy answers: stops, mandatory window, fuel and tyres to the flag.
- Driving tips: brake bias direction from lock-ups, shift points per gear, minimum speeds.
- Setup experiments for brake bias, ABS, TC, engine map and engine braking, with before/after comparison.
- New dashboards: full dashboard and a read-only race page for a laptop; both keep the last data after the race.
- Never falls back to a computer voice when your voice clone was chosen.
- Settings file problems are written to the log.
