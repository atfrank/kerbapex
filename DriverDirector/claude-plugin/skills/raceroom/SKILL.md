---
name: raceroom
description: Make a video of a RaceRoom Racing Experience replay (cameras cycled with the replay's own keys, leaderboard and stats overlay from the game's telemetry, title card, fades) and, when the user asks, upload it to their YouTube channel as a private draft. Use when the user wants a RaceRoom replay turned into a video, or to know what RaceRoom replays they have.
argument-hint: "[replay name or 'my last race']"
---

# RaceRoom videos

Helper: `python "${CLAUDE_PLUGIN_ROOT}/scripts/dd.py" raceroom <command>` (called `dd raceroom` below). It runs the app's own command line and streams its output; no DriverDirector server is needed. OBS must be installed (the command starts it and builds the "RaceRoom" scene by itself).

## The user's PC must be free
`make` drives the RaceRoom window with real key presses and clicks for the whole replay (a 17 minute race takes about 22 minutes with the finishing). RaceRoom minimises as soon as another window takes focus and the run fails; keys and clicks that land in the user's other windows are also a risk. **Ask the user to leave the PC alone and wait for their yes before starting `make`**, and if they are playing a game (live), do not start. If a run fails with "could not bring RaceRoom to the front", someone used the PC: say so and wait for them to say it is free.

## 1. Find the replay
`dd raceroom list` shows the replay library (name, session, length, finishing place, car), newest first. "My last race" is the first `Race` row. Qualifying and practice replays work too. Use the full name from the list.

## 2. Make the video
```
dd raceroom make "<replay name>" --restart
```
- `--restart` quits and relaunches RaceRoom first. **Always use it**: exiting a replay and loading another re-opens the first one.
- The run is the **standard video**: the replay is played twice. Pass 1 is the main picture, the cockpit view only (the driving group's Cockpit), with the leaderboard overlay and the game sound. Pass 2 (RaceRoom is restarted in between) shows every camera but the main picture's (external, trackside cycle, the 10 onboard cameras, and the driving group's Hood, Nose and Chase; `inset_angles` in the settings) without overlay, and is laid in a bordered box in the top right corner, cut to the same moment using the driver's progress in the telemetry. It stops when the replay wraps to its start, builds the finished video (title, fades) in OBS's output folder and **closes the game** when done (`--stay` keeps it open). A race takes about 45 minutes. `--no-inset` makes the old single-pass video (all camera groups in the main picture).
- Try a short range first when something changed: `--start 4 --minutes 1.5` (minutes into the replay). `--no-overlay` leaves the leaderboard off. The first minutes of a race are a static grid. The replay bar is looked for on screen and H pressed until it is gone (`RaceRoomGame.hide_bar`); still check the bottom strip of a frame.
- `--no-inset --cockpit` makes the **simple cockpit video**: one pass, cockpit only, with the leaderboard (about half the time).
- **Several races / one joined video:** `dd raceroom last N [--join] [--upload] [make options]` makes the newest N races, oldest first, each tried twice. `--join` puts them end to end as `RaceRoom_<date>_<N>-races_<driver>.mp4` with chapters (each race's start, halfway, closing laps) and deletes the parts; `--upload` checks the YouTube sign-in **before** recording and uploads as private drafts (each race, or the joined video), printing `link:` lines. Use this instead of a hand-written queue script.
- What `make` does to stay alive (all found the hard way, 2026-11):
  - It **checks the video drive first** and answers `CANNOT START: the video drive is too full ...` (exit code 3) instead of recording. A full drive makes OBS stop part-way ("Recording stopped because of low disk space" in OBS's log) and looks like an encoder fault: check `df` before blaming OBS. About 0.9 GB per minute per pass, plus the finished video. `--make-room` deletes the **oldest finished videos** until it fits: only with the user's say.
  - It **deletes the raw recordings** when it ends (only finished videos are kept); `--keep-raw` keeps them.
  - It **starts a fresh OBS** each time (`--keep-obs` skips that): an OBS that had a recording cut short can hang on the next start, and stopping a recording that never began crashes it.
  - It **gives up when OBS stops recording** (`RecordingLost`) instead of playing the replay to the end, and it waits for the game's telemetry and reloads the overlay page (else no leaderboard, or an unstyled one).
  - The menu clicks are measured on a full-screen game, and the user may play windowed. So each run keeps the user's `graphics_options.xml` (also copied to `StintRadioData\video_runs\graphics_options.user.xml`), starts the game in `raceroom.window_mode` (2) at the screen's full size, and puts the user's file back when it quits the game. A killed RaceRoom can also rewrite it as 1024x768; the same restore covers that. Never change the user's display settings in any other way. After a failed run, check the file matches the user's copy.
- Run it in the background and follow the output; it prints `video: <path>` at the end. It can only be checked by looking: take frames with ffmpeg (`-ss` before `-i` so it is fast) at several times and look at them. Check the replay moves (the picture is not the same grid at minute 5 and 10), the overlay shows names and gaps, and the title card is there.

## 3. Upload (only on the user's say)
Nothing is uploaded unless the user asks. They may ask for "post"; that means a **private** draft first: the user looks at it on YouTube and makes it public themselves.
```
dd raceroom upload "<video path>" "<replay name>"          # private by default
```
It drafts the title ("<driver> | <track> <session> | RaceRoom Racing Experience") and description from the replay, uploads (about 4.5 GB for a race, 20 minutes) and prints the link. `--privacy unlisted|public` only when the user said so for this video. YouTube must be connected (`dd youtube`; see the publish skill).

## Settings (config `raceroom`, `dd settings` does not cover it: edit the app's settings file)
`driver` (the video is about this driver; a race replay's header lists the whole grid), `inset` (on), `main_weights` and `inset_weights` (camera groups of the two passes), `inset_size`, `weights` (camera groups of a `--no-inset` video), `shot_s`, `hide_ui`, `title_s`, `fade_s`, `overlay`, `overlay_zoom`, `tags`.

## What is known
- Replay keys: Space play/pause, Insert driving cameras (from another group it steps Hood, Nose, Chase, Cockpit and wraps, so the cockpit is 4 presses after Home; Chase is only ever flashed past; inside the group it carries on from where it is, which `RaceRoomGame.driving_at` tracks), Home onboard (10 cameras), Page Down / End external (static, aerial, action, TV), Page Up chase, H hides the replay bar. The bar's Select Camera list names every camera and could be clicked.
- The game's telemetry (shared memory `$R3E`) updates while a replay plays and is what the overlay reads; lap and sector times match the session report exactly. Session reports exist only for qualifying runs.
- A replay never stops at its end: it loops. The run detects the wrap from the telemetry.
