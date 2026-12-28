# Changelog

## Unreleased

- A "Move videos now" button in the recording panel moves the finished recordings to the "When finished, move to" folder at once, instead of waiting for the next recording.
- The rev bar on the overlay: the engine speed in rpm and gear, a tick at the best point to change up (from your own shifts), amber close to it and red with SHIFT at it.
- The voice says a place as a person does: "position sixteen", not "P16" (the text on screen is unchanged).
- The map on the overlay: a yellow stretch where a sector has a yellow flag out, and a halo under the track showing where the last lap gained (green) or lost (red) time against the reference.
- Self-improvement mode: no daily limit on builds any more. It still tries one change at a time and reviews at most six sessions a day.
- YouTube uploads: when the channel has reached YouTube's upload limit, KerbApex says so in plain words, the reason stays under the buttons, and
  every upload is written to `uploads.log` (Logs tab).
- **Self-improvement mode** (Improve tab, `live.self_improve`, off by default; `selfimprove.py`): after a session of five laps or more, once you are
  not driving, the engineer reviews with Claude how he did, tells you the one thing he will try, tries it for one or two sessions of the same kind,
  and keeps it only when its number clearly came down. "That was better" and "go back" decide it at once. Small things are tuned within fixed
  limits; other changes are built in a sandbox, tested, merged on this PC and reverted if they do not help.
- **Recordings in 4K** (`recording.size`: `4k`, `1440p` or `game`): the picture is enlarged with a sharp filter whatever the size of the game's
  window, the overlay is drawn at that size, and the picture quality is about 200 Mbit/s instead of 30 (`recording.bitrate_mbps` up to 400).
  About 100 GB an hour; with less room on the drive the quality is lowered by itself, and a note says so.
- **A tutorial with pictures** (`docs/tutorial/index.html`): every screen of KerbApex with numbered explanations. All documentation was brought up to date.
- **Recordings: you hear the car and yourself.** Windows' Media Player played the engineer's own track instead of the full mix, so the separate
  tracks are now hidden from players and YouTube (`mp4tracks.py`; `record tracks show FILE` brings them back). Your voice comes from the
  push-to-talk microphone instead of whatever Windows' default is, and is 12 dB louder (`recording.mic_boost_db`).
- Studio: **Connect YouTube**. The button signs you in on Google's page in the browser and then shows the connected channel.
- **Your corners against the race leader** (`leaderpace.py`): ask "compare my corner speeds and braking points with the leader". In a race the
  leader's position and speed are recorded once a second; from three clean laps on he tells you about how much minimum speed, braking distance and
  time you lose in which corners, and says so when the leader is in another class. All values are approximate.
- Studio: **Show recordings** and *Upload to YouTube…* open at the newest recording, also after it was moved to another drive.
  The windows for choosing a folder say that they show no videos.
- **Live recordings move to another drive by themselves** (`recordings.py`, setting `recording.move_to`, Studio: "When finished, move to"). It
  waits while you drive or record, and removes the original only after the copy was read back and is the same. When the other drive drops
  out or is full, the recording stays where it is.
- **Upload to YouTube for live recordings** (Studio tab): a private draft, with the track, car and result from the race's replay. You see
  the title and text first.
- **Record while you drive** (Studio tab, `livecapture.py`): the game, the overlay, your camera in a box you can place, and the sound on four
  tracks (everything, game, microphone, engineer), with a hidden OBS of KerbApex's own. Start and stop by hand, or by itself with every race;
  it stops when you are back in the main menu. Your own OBS is copied, never changed. The graphics card's encoder does the work, OBS runs
  below normal priority and is not started in the middle of a race. It checks for room first, stops before the drive is full, and warns when
  frames are lost. Microphone and camera are off until you tick them. Settings: `recording` (docs/SETTINGS.md); command line:
  `python -m stintradio record setup|start|watch|stop|status`.

## 1.0.0-rc.3 (2026-12-27)

- **A sensible race start** (`racestart.py`): on the grid he only says how long the race is, where you start, and good luck; no corners, lap times or
  start fuel. Until thirty seconds after green there are no local yellows, blue flags, turn numbers or braking calls; a yellow still out then is called.
  Gaps, the car behind, traffic and the battle start after lap one (or two and a half minutes). Lap one's time from a standing start is
  not judged; he says where you are and the places won or lost. Safety car and penalties are always called. "Fifteen minutes to go"
  is not said at the start of a fifteen-minute race. In any session, no yellow is called while you stand in the pits, or for your own spin.
- **A phrase bank** (`phrases.py`): over 550 ways to say what he says most, 7 to 22 for each frequent call (it was 2 to 6). One is not used again
  before the others were, also after a restart (`phrases_used.json`), and calls in a row do not begin alike.
- **Less said about what has not changed**: a turn number comes back after three laps, then six, then twelve. A car of another class is called
  as traffic only when it laps you or its class is really faster, at most one call in 25 seconds. A lap time is compared with the
  reference on one lap and with the lap before on the next. A second briefing does not go through the same corners again. Your name comes in at most every fifth call.
- **The Qwen voice** (`voice_engine: qwen`, `qwen.py`): the engineer in the voice of any short recording, made on this PC's graphics card.
  You set it up yourself (see the user guide). `python -m stintradio qwen record` makes the braking calls and the common calls beforehand, so
  only new sentences are made while you drive, at the lowest graphics priority. A take that rambles is thrown away and made again, and the
  voice's server always ends with StintRadio. Not yet measured: what it costs in frames during a race.
- **One engineer**: the braking calls use only the engineer's own voice and the same team radio as his sentences; before, they were a second,
  cleaner voice with other voices mixed in. He never says two things at a time: a braking call that is due while he (or you) is talking is
  skipped whole for that pass, never late and never from the middle, and once he counts, nothing else starts until "brake".
- **"Stop the braking calls"** (`live.brake_calls`): silences the countdown, turn numbers and where-to-brake calls, and nothing else. "Braking
  calls back on" undoes it. Kept over a restart. Before, the countdown could not be switched off by radio.
- **He remembers what he told you** (`advice.py`): with the lap plan on, each corner's advice is said once, watched, and followed up after three laps:
  sorted (after three clean laps, said once), better (with the numbers), or still there (said once more, then left alone). No corner is
  talked about more than that, at most two things are said in a plan, and vague tips are gone. Kept
  over sessions and restarts for three hours per track and car. The car ahead's gain, a rival right behind and fuel saving are followed up the same way.
- **"Look for the braking boards"** (`boardlook.py`): the engineer takes up to three pictures of the game on the way to each braking point (60 m and 30 m before it, and at it), has Claude read which board, cone or other landmark really stands there, and calls that instead of the estimated board. One corner: "look for the board at turn three"; "stop taking pictures" ends it. A mark has to be seen in two pictures to count. Where the pictures are clear and show nothing, only the turn number is said; where they are not clear, the estimate stays. What you named yourself is never replaced. He takes pictures only after you ask, only while the game is the window in front; StintRadio does not save them, and they go to Claude through your own CLI login.
- **"Tell me when the tyres are up to temperature"**: the engineer calls it once, when all four tyres are in their window, or have reached a temperature you name ("tell me when they are at eighty-five degrees"). RaceRoom gives its own window; Le Mans Ultimate gives none, so there it is a rule of thumb per compound, and the engineer says so. A tyre that is over the window is named. Not called in the pits.
- **A restart no longer loses a feature build**: StintRadio finds the build that was going (and the ones waiting) again, waits for it and puts it in; one that died is built again once.
- **No terminal over the game**: the plugin's start command and the feature builds start their programs without a console window.
- **Where to brake, by what you can see** (`live.brake_marks`, on by default; `landmarks.py`): the turn-number call now says it too, "Turn one, brake just after the hundred board." The board is the one nearest the reference lap's braking point, worked out from the metres to where that lap turns in; no sim tells which boards really stand there. Name what you see instead: "turn three, brake at the marshal post", "the landmark for turn four is the bridge", "there are no boards at turn five", "forget the landmark at turn three". Kept per track in `landmarks.json`. "Stop calling the braking points" leaves the turn numbers alone. Without a board near, or a clear turn-in, only the number is said.
- **Less repetition on the radio** (`recall.py`): a turn number, a tip in the lap plan, a corner debrief or where the car ahead gains is not said again for three laps unless something changed. The same goes for a local yellow in the same sector; another sector, or one that was clear for a whole lap, counts as new. A call counts only once you have heard it. The plan begins in different ways, and there are ten phrases instead of four while he looks something up, each used once before any comes back. "Call out the turn numbers" on the radio names every turn again.
- **Features built while you race clash less**: when a finished build overlaps with code that changed meanwhile, it is brought up to date in its own folder and checked again before it goes in; when files it needs are being edited, it waits and goes in later instead of being thrown away.
- **"Hi Bono" learns your voice**: a push-to-talk question that starts with the name shows how the listener misheard it, and that spelling wakes the engineer from then on (`ears_learned.json`: only those words). A question after a learned spelling is answered only if its transcription has the name; one that is wrong twice is dropped.
- The Studio tab's replay list has the panel's dark colours; it was light text on white.
- "Hey Bono, do I have damage?" is answered as a question; short questions after a greeting were taken for a radio check.
- **Tell the engineer about a setup change** (`setupchange.py`): say "I changed my wing to six" (or "up two clicks on the wing", "I moved the brake bias to 54.5"). It is logged with its value and lap; after three clean laps the engineer reports lap time, sectors, speed on the straights, minimum corner speeds, tyre temperatures and wear against the clean laps before the change, or your reference lap when there are none. When the fuel load, tyre age, track wetness or scattered laps also differ, he says so and gives no verdict. `/race` shows how many of the three laps are done.
- **Faster answers**: push-to-talk needs one press, it stops when you stop talking (`live.ptt_auto_stop`); before, a question without a second press waited for the 12-second limit. Fuel, position and gaps, and laps to go are answered from the live data without Claude. For other questions the engineer says at once that he is checking, and with Kokoro he starts on the first sentence while the rest is being made. Sounds the transcription notes in brackets are ignored. audio.log has the time each question took, and that talk was heard (never the words).
- **A livelier engineer** (`live.lively`, on by default; `wording.py`): the calls that come back all race long are said in different ways, none again before the others were used. With Kokoro, flags, battles, places won and good laps are said quicker and brighter, and every countdown word has three takes. Once a corner has been counted down four times, its countdowns get shorter. New: "Up to P5" and "Down to P7".
- **Hands-free: say "Hi Bono"** (`live.listen`, off by default; `ears.py`, `ears.ps1`): StintRadio listens for the engineer's name with Windows' own offline speech recogniser. "Hi Bono, how much fuel do I have left?" is answered at once; after "Hi Bono" alone the engineer says "Go ahead" and waits eight seconds for the question. Other talk is not kept or sent anywhere. Push-to-talk still works. `live.listen_confidence` sets how sure it must be.
- **The right game**: with `live.game` `auto`, StintRadio picks the game that is running (Le Mans Ultimate used to count as there once installed) and changes over when you start the other one. He checks in when you come on track. The panel's overlay follows whichever is open.
- **Fixed**: the note on a corner was lost (a TypeError in `errors.log`) wherever the reference short-shifts out of it.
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

- **Braking guide on the overlay** (`live.brake_guide`, on by default; `brakeguide.py`): over the last 300 m before the reference lap's braking point the native overlay's next-turn block becomes "TURN 5 · 120 m" with a filling bar, then a solid red "T5 BRAKE NOW" when the car gets there. "Hide the braking guide" / "show the braking guide" on the radio switches it until restart; the spoken calls are not touched. Corners the reference takes without braking have no countdown.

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
