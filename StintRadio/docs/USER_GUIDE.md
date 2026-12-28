# KerbApex User Guide

Prefer pictures? The [tutorial](tutorial/index.html) shows every screen with numbered explanations (open it in a browser).

## 0. The KerbApex control panel

Double-click **Start KerbApex.bat** (or run `python -m stintradio gui`). One window to run everything:

- **Control:** live status of StintRadio, the race engineer, the game, the overlay and the voice. **Start everything** / **Stop everything**;
  Start and Stop for *StintRadio + engineer* and for the *Overlay*, with Move / resize. **Clear stray overlays** closes every overlay when more
  than one is showing; **Reset everything** ends all copies and starts one of each (not during a race). **Main dashboard**, **Race page** and
  **Copy laptop address** open the web pages.
- **Overlay:** the look of the overlay window over the game, all remembered: shape (wide, square, tall, banner), size in pixels or
  bigger / smaller, which corner of the game window and how far in, dark or light, the KerbApex border, how solid it is, and which window
  (the see-through one or the browser one). A button unlocks it for dragging. The hotkeys still work and the tab follows them.
- **Settings:** the common options (game, voice, style, how much the engineer says, countdown, coaching laps, reference,
  push-to-talk, hands-free, laptop page, session data). Save writes them; Save and restart coach applies them at once.
  When StintRadio is not running the panel edits the settings file directly.
- **Tools:** driving suggestions (brake bias, shift points, minimum speeds), the session briefing, force-feedback advice, the Coach Dave lap import,
  "Check my setup" (what is missing and how to fix it), the supported sims, a two-minute check of which program makes a sound, and the improvement
  rounds (a headless Claude session on its own branch; nothing is merged without you).
- **Studio:** record your race while you drive, upload it, and make videos of RaceRoom replays (sections 8 and 9).
- **Improve:** self-improvement mode, what the engineer is trying and what he did (section 10).
- **Logs:** `stintradio.log`, the sound-by-sound `audio.log` and `uploads.log` (every YouTube upload and why one failed), refreshed as you watch.

The panel can be closed at any time: it only talks to StintRadio and never stops it by itself.

## 1. First-time setup

1. **Install** it as described in the [README](../../README.md#install), double-click **Start KerbApex.bat** and press **Start everything**.
   No other window opens; the dashboard is at <http://127.0.0.1:6420/>. (`Start StintRadio.bat` runs only the engine, in a console window that
   has to stay open.)
2. **RaceRoom:** nothing to change. Its live data is always on.
   **Le Mans Ultimate:** in the game's settings turn **Enable Plugins** on, then restart the game once.
3. **Voice:** choose one in the Settings tab.
   - `elevenlabs`, your own cloned voice: set the environment variable `ELEVENLABS_API_KEY` to your ElevenLabs key (Windows: Settings > System > About >
     Advanced system settings > Environment Variables). The key is read only from there; StintRadio never stores it.
   - Put your voice id in `%APPDATA%\StintRadio\settings.json` under `voice.elevenlabs_voice_id`, and set
     `live.voice_engine` to `elevenlabs`.
   - Or use Kokoro, free and made on your PC: run `python -m stintradio kokoro install` once (about 0.5 GB), then choose
     `kokoro` as the voice. `live.kokoro_voice` picks the speaker. Try one with
     `python -m stintradio kokoro say "Box this lap." test.wav bm_george`.
   - **Asking questions aloud needs the ElevenLabs key with every voice**, because ElevenLabs writes out what you said.
   - Or `qwen`: Qwen3-TTS on your graphics card, in the voice of any short recording. There is no installer. In
     `<data folder>\qwen` it needs a Vulkan build of [qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp)
     (`build-vk\tts-server.exe`), its 1.7B base and tokenizer Q8 models (`models\`), and `voices\<name>.wav` with the words
     said in it as `<name>.txt`. Only use your own voice, a made-up one, or one whose owner agreed. It keeps about 3 GB of
     graphics memory while StintRadio runs. `python -m stintradio qwen status` lists what is missing; run
     `python -m stintradio qwen record` once while no game is being driven, so the common calls are made beforehand.
   - `windows`, the default: the plain offline Windows voice, nothing to set up. If you chose `elevenlabs` and it is unavailable, the engineer stays quiet rather than switching to a computer voice.
4. **Names:** *Your name for the engineer* (`live.driver_name`; blank uses the name from the game, RaceRoom), and *The engineer's name*
   (`live.engineer_name`), which you need for hands-free questions.

## 2. A session

Start the game, go onto the track. When the game's data appears *Race engineer* on the Control tab changes from *waiting* to *driving*.

**References.** The engineer compares each corner with a reference lap:
- in a race, the fastest lap anyone has set so far, once it is faster than your own reference (`live.reference: leader`);
- otherwise your own best lap on that car and track. Laps you drive are stored automatically.

The first laps on a new car and track have no reference. Drive a few clean laps; the engineer starts coaching when it has one.

**What you hear** (only on straights, never close to a braking point):
- At the start of a lap: one plan for it, with up to three things to try (`live.lap_plan`).
- After a lap: the time, the gap, and the corner that cost the most with the reason.
- For the first `live.coach_laps` laps (default 5): full coaching. After that it speaks when something is worth
  saying: a new best, a lap that changed by 0.4 s or more, a big loss, a habit that is still there.
- "Nailed it" calls when a corner matches the reference, with what was right.
- In races: your position and gaps, drivers around you by name, battle calls ("Maria is taking two tenths from you in the chicane").
- Before each corner its number and where the reference lap brakes ("Turn one, brake just after the hundred board."). The board is
  worked out from distances, so it may not be there: say "there are no boards at turn one", or name what you see, "turn one, brake
  at the bridge". It is remembered for that track; "forget the landmark at turn one" undoes it. `live.brake_marks` turns it off.
- **Real boards instead of estimated ones.** Say "look for the braking boards" (or "look for the board at turn three"). Over the next
  laps the engineer takes pictures of the game at the braking points, has Claude read what stands there, tells you how many marks he
  found and calls those from then on. Drive in the view you race in, by day if you can. The game has to be the window in front;
  borderless window mode is the safest. "Stop taking pictures" ends it; what you named yourself stays.
- **He says it once, then follows it up.** Advice for a corner is not repeated every lap. After a few laps he tells you what came of it:
  sorted, better, or still there. A fixed corner is not mentioned again unless the problem returns.
- **"Stop the braking calls"** silences the countdowns, turn numbers and where-to-brake calls and leaves everything else on. "Braking calls
  back on" brings them back. He also skips a braking call when he is in the middle of saying something.
- Braking countdowns for the corner you are working on (`live.countdown`: focus, all or off).

**Setup changes.** Tell the engineer what you changed: "I changed my rear wing to six", "I went up two clicks on the wing", "I set the
wing to seven and the front anti-roll bar to three". He logs it, and after three clean laps compares lap time, sectors, speed on the
straights, minimum corner speeds and the tyres with your clean laps before it (or your reference lap). A wing or a spring counts from
your last pit visit, brake bias and ABS from the lap you say it on. Tell him another change before the report and they are judged
together. He only knows what you tell him: the game does not show him the wing.

## 2b. Before a session, and in the pits

- **Race start.** On the grid he keeps it short: the length of the race and your place. Yellows, blue flags and braking calls start thirty
  seconds after green, gaps and the cars around you after the first lap. Safety car and penalties are always called.
- **Briefing.** When a new session starts (practice, qualifying, a race, the next race of the weekend, or the same one restarted)
  and you are on the grid or in the pit lane, the engineer gives a short briefing, once: the lap to beat, and the one to three corners
  where your earlier runs here lost the most time, with the habit behind each ("at turn five you tend to brake about ten metres early,
  so go a touch deeper"). It is advice for laps you have not driven yet. With little history here it says so and starts pointers once it
  has seen a few laps. Switch it off with `live.briefing` ("Briefing before a session" in the panel's Settings tab). **Tools > Session
  briefing** shows what it would say now, and `sr briefing race say` speaks it, without driving.
- **A new session starts fresh.** Laps, notes and calls of the last session are forgotten.
- **In the pits.** While the car is in the pit lane the engineer does not judge corners or count down braking points, and a lap that
  went through the pit lane is not judged, saved as a reference or debriefed. In a race it says when you are in ("the tyres are about
  thirty percent worn") and, after a stop, that the next lap is an out-lap. In practice and qualifying it just stays quiet.

## 3. Asking questions

Two ways. Both need the ElevenLabs key (it writes out what you said) and a microphone (`live.ptt_mic`, blank for the first one).

- **Push-to-talk** (`live.ptt`): press the button once (right Ctrl, or a wheel button such as `joy1:5`), ask, and stop talking: it ends by itself.
- **Hands-free** (`live.listen`, *Always listen for the engineer's name*): give him a name, then say "Hi Sam, how much fuel do I have left?" After
  "Hi Sam" alone he says "Go ahead" and waits eight seconds. Wear a headset, so the microphone does not hear him.

Fuel, position, gaps and laps to go are answered at once; other questions go through the Claude CLI and take some seconds. Examples:

- "Do I need to pit?" / "What is my pit strategy?" — fuel and tyres to the flag, the window, a recommendation.
- "Where am I losing time?" — the biggest corner losses.
- "Compare my corner speeds and braking points with the leader": in a race, once the leader has done three clean laps and you have done
  one. The game shows no pedals of other cars, so it is worked out from their position and speed once a second: read it as "about".
- "How are my tyres?" / "How much fuel?" / "Do I have damage?"
- "What lap times are the others doing?": last and best laps, and the fastest in each class.
- "What's the weather doing?" (Le Mans Ultimate; RaceRoom gives no rain data.)
- "Set the next stop to forty litres, mediums, all four" / "box on lap 32" / "read back the pit menu": he keeps the plan and reads it back. In
  RaceRoom you set the pit menu yourself and he says what still differs. In Le Mans Ultimate he can set it (`live.pit_menu_write`, off by default).
- "Check my tyres in three laps" / "tell me when it rains" / "tell me when the gap behind drops under a second": a job he does once (at most eight).
- "Tell me when the tyres are up to temperature" / "... when they are at eighty-five degrees" — one call when all four are.
- "Remember that I want no tyre talk before lap five" / "Forget that": notes he keeps, also after a restart.
- "Update my setup" (Le Mans Ultimate): Claude proposes a few small changes from your run, written to a **new** setup file beside yours. It also
  happens after practice and qualifying (`live.setup_after_runs`).
- **Something he cannot do yet:** ask for it, and Claude builds it on a copy of the code while you drive. It goes in only when all tests pass, and
  StintRadio restarts itself with it. It uses your Claude usage and needs the source download; `live.build_requests` turns it off.

Answers are short, spoken, and use only measured data. Where something is unknown (rival pit stops, compound
choices, pit-lane time loss), it says so.

## 4. Driving tips and setup experiments

- **Tips** (`Suggestions` on the dashboard, or `sr tips`): brake bias direction from lock-ups, shift points per gear,
  minimum speeds per corner, from your recorded laps. Brake bias is advised as a direction only (towards the rear or
  front); the in-game scale is not interpreted.
- **Experiments:** when you change brake bias, ABS, traction control, engine map or engine braking and leave it for
  two seconds, an experiment starts. The engineer compares up to three clean laps before with two after, then says
  keep, revert, mixed or no difference. It can also propose one: "For the next lap, try brake bias a click rearward."

## 5. Dashboards

- `http://127.0.0.1:6420/`: delta, speed and gear, pedals, the next braking point, corner notes, suggestions.
  In exclusive-fullscreen use the Steam overlay: Shift+Tab, web browser, enter the address, pin it.
- The overlay over a windowed or borderless game: the control panel's Overlay Start, or `python -m stintradio overlay`. **See-through** in the
  Overlay tab (`--engine native`) is a window with no background at all; **Browser window** is the older one.
- **The map on the overlay** shows two things on top of the track. A **yellow** stretch is a sector with a yellow flag out now; the game reports flags per sector, so the stretch covers the whole sector, not one spot. A sector's end is only known after you have driven a full lap of that track with sector times, so no yellow shows before that. A **halo** under the track shows where your last completed lap gained or lost time against the reference lap: **green** where you gained, **red** where you lost, stronger the more time it was. It is drawn after each lap, not live.
- **The rev bar** under the map shows the engine speed now, in rpm, with the gear. The tick is the best point to change up in that gear, worked out from your own shifts after each lap (it is blank until a few laps have been driven in that gear). The bar goes **amber** within 400 rpm of that point and **red**, with SHIFT written on it, at the point.
  Keys that work while the game has the focus, all with **Ctrl+Alt**: **O** move / resize, **S** next shape, **=** and **-** bigger and smaller,
  **B** border, **M** KerbApex mark, **T** light or dark, **R** reset the layout, **Q** close.
  Before each corner it counts down to the reference lap's braking point ("TURN 5 · 120 m"), then shows "T5 BRAKE NOW". Say "hide
  the braking guide" or "show the braking guide", or set `live.brake_guide`. It needs a reference lap.
- `http://<this PC's address>:6420/race`: a read-only race page for a laptop or phone (gaps, position, fuel, tyres,
  experiment status). Turn on `live.lan` and allow StintRadio through the Windows firewall for private networks.
  Other devices can open only this page.
- Both pages keep the last data on screen when the game closes, with a "last data" banner.

## 6. Your data

Everything is stored in `%APPDATA%\StintRadio`: settings, saved laps, corner maps, session recordings (SQLite, kept
60 days or 5 GB), cached voice clips, and a log. **Open data folder** in the Logs tab shows it. To keep it somewhere else, put that folder's path in
`%APPDATA%\StintRadio\data_dir.txt`, or in the environment variable `STINTRADIO_DATA`. See [Privacy](PRIVACY.md).

## 7. Command line and Claude plugin

`sr` (in the install folder, `plugin\scripts\sr.py`) controls a running app: `health`, `start`, `on`, `off`, `state`, `tips`, `briefing`,
`settings`, `import`, `replay`, `ffb`, `home`, `quit`. The Claude plugin adds a `radio` skill and read-only data tools; see the
[technical reference](REFERENCE.md).


## 8. Recording while you drive

At the top of the **Studio** tab, KerbApex records your race as you drive it: the game, the overlay, your camera and the sound. It needs
OBS Studio on this PC, a graphics card from AMD (it uses the card's own video encoder), and the game in windowed or borderless mode.

1. **Set up recording** (once, not during a race). It copies the OBS you have (about 600 MB) into KerbApex's data folder and starts the
   copy once. Windows may ask about network access: choose **Cancel**, it only talks to this PC. Your own OBS, its scenes and accounts are not touched.
2. Choose what is in it: **Overlay**, **Microphone** and **Camera** (both off until you tick them). In the boxes beside them you can type a part
   of the device's name, such as `C920`; blank takes the usual one. The camera box has a corner, a width and a distance from the edges.
3. Press **Start recording** and **Stop**, or set **By itself** to *Every race* or *Every session*. It then gets ready while you are in the
   menu, starts when you are in the car, and stops when you go back to the main menu, so what you say after the flag is still in it.
   **Stop** ends only the recording of this race; set *By itself* to *Off* to end the waiting. It carries on when you close the panel.

The file is an MP4 with four sound tracks: 1 everything, 2 the game, 3 your microphone, 4 the engineer. Only the first
can be seen by video players and YouTube, because Windows' Media Player would play the last one (the engineer without the car). To use the separate tracks in an editor, run
`python -m stintradio record tracks show FILE`; `hide` puts it back. Your voice comes from the microphone you use for push-to-talk unless you
type another one in the box, and is made louder (`recording.mic_boost_db`, 12 dB). When the engineer speaks he turns the game down, and the recording has that too. While StintRadio is off, track 1 is all of the PC's sound instead, with the
effects Windows adds for your headphones (*Loudness Equalization* makes it much louder); tracks 2 to 4 never have those. The picture is only the game: notifications and
other windows cannot get into it.

**So that it does not cost you the race:** the encoding is done by the graphics card's video part, OBS runs hidden and below normal priority,
and it is never started in the middle of a race by itself. If the recorder fails, the game and the engineer carry on. The line under the
buttons counts lost frames and turns yellow when there are too many: then set `recording.size` to `1440p` or `game`, or lower `recording.fps`. Turn off the
capture functions of AMD Software (also *Instant GIF* and *Instant Replay*), or the card encodes everything twice. Do not record into a folder that Dropbox or
OneDrive uploads.

**Picture quality:** the recording is 4K (3840 wide) even when the game's window is smaller, at 200 Mbit/s. Enlarging adds no detail to the
game, but the overlay's text is drawn sharper, and YouTube gives a 4K video a much better picture than a 1080p one. For real extra detail
run the game itself at a higher resolution. In a window with a title bar the picture is a little smaller than the screen; borderless
uses all of it. `recording.size` can be `1440p` or `game` (as large as the window) instead: close KerbApex and StintRadio, change it in
`settings.json` (Logs tab, *Open data folder*), and start again.

**Room:** about 100 GB an hour in 4K (a 20-minute race is about 33 GB), 75 GB at `1440p`, 60 GB for a 1920x1080 window with `game`. When the drive has less room than an hour
(`recording.minutes`) needs, the quality is lowered by itself, but never below 40 Mbit/s, and a note says so. A recording does not start without room for that, and stops while 10 GB is left (`recording.keep_free_gb`). A recording cut short by a crash still plays.
When the drive of your folder drops out (a USB drive can), the recording goes to *Videos\KerbApex* instead, or goes on in a second file.

**Moving to another drive:** put a folder in *When finished, move to*. Every finished recording then goes there while you are not driving;
the original is removed only when the copy is proven the same. If that drive is full or does not answer, the recording stays where it is and
is tried again after the next one. Recording straight to a fast inner drive and moving afterwards is safer than recording to a USB drive.

**YouTube:** *Upload to YouTube…* lets you pick a recording and shows the title and text it will get (from the replay of that race, so the
replay must still be in RaceRoom's folder). It uploads as a private draft; you make it public yourself, on YouTube. Press
*Connect YouTube* first: you sign in on Google's own page, and the button then shows your channel. The first time it asks for a file from
your own Google Cloud project (DriverDirector's README says how to get it). This runs from the source download only.

A higher resolution than your screen's: AMD's Virtual Super Resolution lets the game run at one, and the recorder follows the game's
window. It costs the game as much as a real screen of that size would.

## 9. Studio: videos of your races

The **Studio** tab lists your RaceRoom replays. Pick one and press **Make the video**: KerbApex restarts the game, plays the replay through
twice (once for the cockpit picture, once for the other camera views shown in a box), records it through OBS and builds the finished video.
A 16-minute race takes about 45 minutes, and **the PC must be left alone** while it runs. The live engineer is stopped for that time.
**Upload as a private draft** sends it to your YouTube channel (connected once in DriverDirector); you make it public yourself.
**With the KerbApex overlay and the engineer in the video** (the tick box, on by default): KerbApex replays what it recorded while you drove that race, in step with the game's replay, so the video shows the overlay (track map, delta, next turn, the corners to work on) and you hear the engineer at the same moments as in the race. This needs the race to have been driven with KerbApex running (its recording is kept in `%APPDATA%\StintRadio\sessions`); a race without a recording is made without them, and the log says so. The box of other views carries neither. **Make the last 5 races** does the newest five in a row (about four hours). Set your name as the driver in DriverDirector's `raceroom.driver` setting so the video is about you. Studio needs OBS and ffmpeg and currently runs
from the source download, not the installer.

## 10. Self-improvement mode

Off until you turn it on: the **Improve** tab, or "turn on self-improvement" on the radio. The engineer then looks at himself:

1. **He writes down** what he said and when, how long each call waited, what you asked, and your laps.
2. **He looks at it** after a session of five laps or more, once you have not been driving for a minute and a half. Claude reads the notes and
   proposes one change, or none.
3. **He tells you** what he is going to try, for example "I read you the gap four times a lap. Next time I'll give it to you about once a lap."
4. **He tries it** for two sessions of the same kind (or one of 15 laps or more), races compared with races.
5. **He keeps it or takes it back.** It stays only when the number it was about came down by a fifth or more, the calls did not go silent, and you did
   not have to ask for them more often. "That was better" or "go back" decides it at once; so do the buttons on the tab.

**Small changes** are how often he makes a call, how late it may be, how early the turn numbers come, how surely he must hear his name, and the
style of his answers. They have fixed limits, and flags, penalties, fuel, traffic and pit calls can never be made quieter.

**Changes of the code** go in without asking you: built on a copy, tested, merged into the code on your PC (never pushed anywhere), and live after the
radio restarts itself. Taking one back undoes that merge and restarts again. This needs the source download and `live.build_requests`.

**Limits:** nothing is reviewed, built, tested or restarted while you drive, and a build that is going on stops when you go on track. One change at a time,
six reviews a day, each with at most one build. It cannot change its own limits, your settings, the recording, the pit menu or the force feedback.

A race or two proves little: traffic and the track differ. Your own word counts for more than the number.

"What are you trying?" gets you a spoken answer. Turning the mode off takes back what was only being tried; what was kept stays, until you press
**Put everything it tuned back**. The notes are in `improve` in the data folder, the last 40 sessions.
