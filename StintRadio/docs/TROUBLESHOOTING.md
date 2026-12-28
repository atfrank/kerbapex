# Troubleshooting

First look: **Tools > Check my setup** in the panel, the dashboard at <http://127.0.0.1:6420/> and the log at `%APPDATA%\StintRadio\stintradio.log`.

| Symptom | Cause and fix |
|---|---|
| Coach status stays **waiting** | The game's live data is not there. RaceRoom: be on track (not in the menu). Le Mans Ultimate: turn **Enable Plugins** on and restart the game. |
| **Nothing is said** | No reference lap yet (drive a few clean laps); or `live.voice_engine` is `elevenlabs` and the key is missing, which keeps the engineer silent on purpose. Check `ELEVENLABS_API_KEY` and the log. Restart StintRadio after setting it. |
| **Nothing is said with Kokoro** | It is not installed: run `python -m stintradio kokoro install`, then restart StintRadio. |
| **Nothing is said with Qwen**, or the game stutters while he talks | `python -m stintradio qwen status` lists what is missing. For stutter, run `python -m stintradio qwen record` while no game is being driven (less is then made during the race), or choose `kokoro`, which uses the processor. |
| **"Hi Bono" is not heard**, or other talk sets it off | Say it, then wait for "Go ahead". Lower `live.listen_confidence` (0.45) if it is missed, raise it (0.7) if other talk sets it off. Use a headset, so the microphone does not hear the engineer. |
| **No map and no engineer in one game** | Set Game to `auto` in the Settings tab; a fixed game ignores the other one. |
| **A different voice** than your clone | The settings file was not read (look for "settings.json could not be read" in the log), so defaults were used. Fix the JSON, delete the `eleven_*` folders in `%APPDATA%\StintRadio\live_voice`, restart. |
| **A computer voice** speaks | Only when `voice_engine` is `windows`. Set it to `elevenlabs` in `settings.json` and restart. |
| Spoken questions do nothing | They need `ELEVENLABS_API_KEY` with every voice (it writes out what you said). Turn on `live.ptt`; check the button name and the microphone (`live.ptt_mic`). Free-form answers need the Claude CLI signed in; otherwise built-in answers are used. |
| **Two overlays**, or two engineers talking | Control tab: **Clear stray overlays**, or **Reset everything** (not during a race). |
| Laptop cannot open `/race` | `live.lan` must be true; allow StintRadio (Python) through the Windows Defender firewall on private networks; use the PC's address, not `127.0.0.1`. |
| Dashboard says "last data" | The game is closed or paused; the page shows the final snapshot on purpose. |
| Tyre wear looks inverted | The page shows percent **worn**. If a car reports wear the other way round, tell us the car. |
| Stops mid-session / high CPU | Close other heavy tools; lower `live.record_hz` (default 10). |
| Port 6420 in use | Another StintRadio is running (`sr quit`), or change `port` in `settings.json`. |

## Recording

| Symptom | Cause and fix |
|---|---|
| **No recording was made** | Before you drive, the line under the buttons must say **Ready**. *The game is minimised*: bring it back to the screen. *By itself* must be *Every race* or *Every session*, and is never started in the middle of a race. |
| A changed setting is ignored | Switch *By itself* to Off, wait about ten seconds, and switch it on again. |
| **Your voice is missing or very soft** | The wrong microphone, often the webcam's. Type a part of the headset's name beside *Microphone*. Loudness is `recording.mic_boost_db`. |
| You hear only the engineer, not the car | An older recording (27 December 2026 or before): `python -m stintradio record tracks hide FILE` hides the separate tracks from the player. |
| **Frames lost** | Turn off the capture functions of AMD Software; set `recording.size` to `1440p` or `game`, or lower `recording.fps`. |
| The recording stayed on the first drive | The other drive was full or did not answer (USB drives drop out). It is tried again after the next recording; `python -m stintradio record move` does it now. |
| **"The picture quality is lowered"** | The drive has no room for an hour in full quality (about 100 GB in 4K). Delete old recordings, or set *When finished, move to* to another drive. |
| The drive is nearly full | In the lowest quality an hour needs about 18 GB, and 10 GB always stays free. With less than that no recording starts, and a running one stops. |
| Files are too big to keep or upload | Set `recording.size` to `1440p` (about 75 GB an hour) or `game` (as large as the game's window). |
| The picture looks soft | Enlarging adds no detail. Run the game borderless at the screen's full size, or at a higher resolution if your graphics card can do it. |
| "Your channel has reached YouTube's limit" | YouTube allows a channel only so many videos in about a day, whatever their size. Try again in a few hours or tomorrow. A verified phone number (`youtube.com/verify`) can raise the limit. |
| An upload failed and you want to know why | The Logs tab, `uploads.log`: every upload with its time and what YouTube answered. |
| *Upload to YouTube…* asks for a file | Press *Connect YouTube* first; [DriverDirector's README](../../DriverDirector/README.md#youtube) says how to get the file. |

Settings changes apply after restart. To collect information for support, send `stintradio.log` and the output of
`sr health` (neither contains your ElevenLabs key).

## Self-improvement mode

| What you see | What to do |
|---|---|
| He never looks at a session | It needs five laps or more with the mode on, then a minute and a half without driving. Six reviews a day at most. The Improve tab says what is going on. |
| "The review did not work" | Usually the Claude CLI is signed out or there is no network. Sign in, then press *Look at the last session now*. |
| He is quieter than you like | Say "go back", or press *Take it back*. For changes he kept before: *Put everything it tuned back*. |
| A change of the code stays on "building" | It is only worked on while you are not driving, and starts again when you were. After three tries it is given up. |
