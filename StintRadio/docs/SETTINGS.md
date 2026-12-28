# Settings reference

Generated from `stintradio/config.py` by `packaging/gen_settings_doc.py`. Settings live in `%APPDATA%\StintRadio\settings.json`; restart StintRadio after editing.

## `live`

| Option | Default | Meaning |
|---|---|---|
| `game` | `auto` | auto (whichever installed sim is running) / raceroom / lmu / demo / the id of any sim adapter you added |
| `replay_session` | `""` | game "replay": the recorded session (sessions\*.sqlite) the engineer replays while a game replay plays (used by Studio) |
| `learn` | `True` | False: nothing this run sees is saved (laps, corner history, memory); used for video runs |
| `game_dir` | `""` | Le Mans Ultimate install folder; blank = find it in the Steam libraries |
| `reference` | `leader` | leader: in races, the time to beat is the fastest lap anyone has set (RaceRoom), or the fastest recorded lap of your class leader (LMU) / best: always your own best lap (or a Coach Dave lap) |
| `style` | `engineer` | engineer: race-engineer radio (lap debrief, one focus corner, race gaps), on the straights only / countdown: a countdown before every braking point |
| `countdown` | `focus` | engineer style: focus (only the corner to work on) / all / off |
| `talk` | `normal` | how much the engineer says unprompted: quiet (urgent calls only) / normal / chatty |
| `brake_guide` | `True` | the overlay window counts down the metres to the reference's braking point before each corner, with the turn number, and says BRAKE NOW there; also on/off by radio ("hide the braking guide") |
| `lap_plan` | `True` | engineer style: the coaching comes once at the start of each lap ("Alex, for the upcoming lap, try ..."), not corner by corner |
| `corner_guide` | `3` | engineer style: name and describe every corner before it ("Turn three, fast right.") for this many laps once a reference lap exists, for a driver who does not know the track yet; 0 = off |
| `turn_calls` | `True` | engineer style: say the turn number before every corner ("Turn one."), numbered as in the reference lap's corner map; also on/off by radio ("stop calling the turns") |
| `brake_marks` | `True` | with the turn number, where to brake by what you can see ("Turn one, brake just after the hundred board."): the distance board nearest the reference's braking point, worked out (no sim says which boards are there), or what you named ("turn three, brake at the bridge"), kept per track |
| `brake_calls` | `True` | the spoken braking calls: the countdown, the turn numbers and where to brake. Off silences only those; also by radio ("stop the braking calls" / "braking calls back on"), which is kept over a restart |
| `briefing` | `True` | engineer style: before each session (practice, qualifying, race) a short briefing from your earlier runs here: the lap to beat and the corners to work on, said as advice for laps not yet driven |
| `coach_laps` | `5` | engineer style: full coaching for this many laps, then only what is needed (a lap time that changed, a big loss, a habit still there) plus a call when a corner is nailed |
| `driver_name` | `""` | what the engineer calls you ("Alex, try to brake a bit later"); blank = your name in the game (RaceRoom) |
| `engineer_name` | `""` | what you call the engineer; it knows this as its own name, never as yours |
| `throttle_cue` | `focus` | "throttle" where the reference gets back on the power: focus (the corner to work on and the guide laps) / all / off |
| `ffb_profile` | `""` | the RaceRoom wheel profile (ControlSet\\NAME.rcs) whose FFB Strength may be changed; blank = the only profile with a real FFB device |
| `record` | `True` | RaceRoom: write the whole live data stream to a session file (%APPDATA%\StintRadio\sessions) |
| `record_hz` | `10.0` | ... this many rows a second |
| `ffb_advice` | `True` | RaceRoom: say if the force feedback strength looks too high (clipping) or too low |
| `ask_tools` | `True` | spoken questions: Claude may query the recorded data stream and saved laps (slower, ~10-25 s) |
| `listen` | `False` | hands-free: always listen for "Hi <engineer_name>", then answer the question (Windows' offline speech recognition; only the question itself is sent on, as with push-to-talk). Wear a headset |
| `listen_confidence` | `0.55` | how sure it must be that it heard the name (0..1): lower it if you are missed, raise it if other talk sets it off |
| `ptt` | `False` | push-to-talk: hold the button, ask the engineer something, hear the answer |
| `ptt_button` | `rctrl` | a key (f9, rctrl, space...) or a wheel button (joy1:5 = device 1, button 5) |
| `ptt_mode` | `toggle` | toggle: press once to start asking, press again to stop (hands stay on the wheel) / hold |
| `ptt_auto_stop` | `True` | toggle mode stops by itself when you stop talking, so one press is enough |
| `ptt_max_s` | `12.0` | toggle mode stops by itself after this many seconds |
| `ptt_beep` | `True` | a short tone when recording starts (high) and stops (low) |
| `build_requests` | `True` | ask for something the engineer cannot do and it is built (sandboxed round), merged if its checks pass, and StintRadio restarts at once with it (wishes.py) |
| `self_improve` | `False` | self-improvement mode: after a session the engineer looks at how he did (with Claude), tells you what he will try, tries it, and keeps it or takes it back (selfimprove.py); also changes of the code |
| `setup_after_runs` | `True` | LMU: after practice or qualifying (or "update my setup" on the radio), a new setup file next to yours with a few changes from the run's data (setuplab.py); nothing is sent to the game |
| `pit_menu_write` | `False` | LMU: a pit plan said on the radio is set in the game's pit menu (its REST API, the requests the game's own UI makes) and read back; off: the engineer only says the plan back |
| `audio_out` | `""` | where the engineer is heard: part of a sound output's name ("G325"); blank = the Windows default |
| `ptt_mic` | `""` | microphone name as Windows lists it; blank = the first one found |
| `ptt_language` | `""` | spoken language code for the question (en, nl); blank = detect |
| `radio_effect` | `True` | team-radio sound on the engineer's calls |
| `lively` | `True` | the engineer says the same call in different ways, and quicker when something happens |
| `natural_pacing` | `True` | the engineer's cached phrases joined with trimmed silence and short natural pauses (after the name, between sentences) instead of butted together |
| `engineer_model` | `eleven_multilingual_v2` | ElevenLabs model for the engineer's sentences (truest to a cloned voice) |
| `voice` | `True` | say "brake in four, three, two, one, brake, second gear" before each braking point |
| `countdown_from` | `4` | seconds before the reference's braking point the countdown starts (1..6) |
| `speak_gear` | `True` | after "brake", the gear the reference lap used in the corner |
| `short_shift` | `True` | "short shift" where the reference changes up early out of a corner |
| `voice_engine` | `windows` | windows (offline) / kokoro (free, on this PC; install it once with python -m stintradio kokoro install) / qwen (free, on this PC's graphics card, any voice; see the user guide) / elevenlabs (voice.elevenlabs_voice_id; phrases are made once with ELEVENLABS_API_KEY and cached) |
| `lan` | `False` | let other devices on the home network (a laptop) open the read-only race page /race |
| `radio_engine` | `""` | voice for the engineer's sentences: kokoro / qwen / chatterbox (free, on this PC, cloned from your countdown words) / elevenlabs / windows; blank = the same as voice_engine |
| `chatterbox_voice` | `""` | a reference WAV of your voice for Chatterbox; blank = made from the countdown clips |
| `chatterbox_threads` | `4` | CPU threads Chatterbox may use (low, so the game keeps its frames) |
| `kokoro_voice` | `bm_george` | Kokoro's voice: British men bm_george, bm_fable, bm_lewis, bm_daniel; British women bf_emma, bf_isabella, bf_alice, bf_lily; American ones start with am_ and af_ |
| `kokoro_speed` | `1.1` | how fast Kokoro talks (0.5..2) |
| `kokoro_threads` | `4` | CPU threads Kokoro may use |
| `qwen_voice` | `lively` | the recording Qwen takes its voice from: voices/<name>.wav in its folder |
| `voice_rate` | `3` | Windows voice speed (-10..10) |
| `voice_boost_db` | `12.0` | how much the cues are compressed and lifted (louder over the engine; 0 = as spoken) |
| `duck_game_db` | `9.0` | how far the game's own volume is turned down while the engineer speaks (0 = never) |
| `voice_drive_db` | `6.0` | a second stage on every cue: hard compression and soft clipping (about 5 dB louder; 0 = off) |
| `countdown_variety` | `True` | vary the countdowns (full, short, just "brake") and the reminders instead of the same every lap |

## `voice`

| Option | Default | Meaning |
|---|---|---|
| `elevenlabs_voice_id` | `JBFqnCBsd6RMkjVDRZzb` | the voice in ElevenLabs' own examples |
| `elevenlabs_model` | `eleven_multilingual_v2` | for the fixed countdown phrases |

## `recording`

| Option | Default | Meaning |
|---|---|---|
| `folder` | `""` | where recordings go; blank = Videos\\KerbApex in your user folder. Not a synced folder (Dropbox, OneDrive) |
| `move_to` | `""` | finished recordings are moved here, to another drive for example, when you are not driving; blank = they stay |
| `auto` | `off` | start and stop by itself: off / race (races only) / session (practice and qualifying too) |
| `fps` | `60` | frames a second; more than your screen shows only costs work |
| `encoder` | `hevc` | the graphics card's own encoder: hevc / av1 / h264 |
| `size` | `4k` | the picture is enlarged to this when the game's window is smaller, because YouTube gives a larger video a much better picture; game = as large as the window |
| `bitrate_mbps` | `0` | picture quality in Mbit/s; 0 = by itself: 200 for 4K, less when the drive has less room |
| `overlay` | `True` | the KerbApex overlay in the picture, where it is on your screen |
| `mic` | `False` | your microphone, on a track of its own |
| `mic_device` | `""` | part of its name ("Headset"); blank = the one of push-to-talk (live.ptt_mic), or else the Windows default |
| `mic_boost_db` | `12` | your voice this much louder in the recording, or the car drowns it; peaks are held back |
| `camera` | `False` | your camera in a box |
| `camera_device` | `""` | part of its name ("C920"); blank = the first one found |
| `camera_corner` | `bottom-left` | where the box is |
| `camera_size` | `0.18` | its width, as a part of the picture's width |
| `camera_dx` | `24` | its distance from the side, in pixels |
| `camera_dy` | `24` | its distance from the top or bottom, in pixels |
| `minutes` | `60` | room for a recording this long must be free before one starts |
| `keep_free_gb` | `10` | recording stops when the drive has less than this left |

## Top level

| Option | Default | Meaning |
|---|---|---|
| `port` | `6420` | The port of the dashboard and API. |
