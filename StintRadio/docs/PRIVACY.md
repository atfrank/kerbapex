# Privacy

StintRadio runs on your PC. It has no account, no telemetry and no analytics.

**Stays on your PC** (`%APPDATA%\StintRadio`, unless you chose another folder): settings, saved laps, recordings of the game's data, cached voice
clips, logs. Delete the folder to remove everything.

**Sent to other services only if you turn them on:**

| Service | When | What is sent |
|---|---|---|
| ElevenLabs | `voice_engine` or `radio_engine` is `elevenlabs` | The text of each sentence to be spoken (once per sentence; clips are cached). Uses your own key from `ELEVENLABS_API_KEY`, under your ElevenLabs terms. |
| ElevenLabs speech-to-text | Every question you ask aloud, with any voice | The recording of that question. It is deleted from this PC once it is written out. |
| Claude (Anthropic) CLI | Spoken free-form questions (`live.ask_tools`) | Your transcribed question and the relevant session facts or query results, via the Claude CLI you are signed in to, under your Anthropic terms. |
| Claude (Anthropic) CLI | Only after you say "look for the braking boards", until that look is over (a few laps at most) | Up to three pictures of the game's window for each braking point, taken only while the game is the window in front. Anything lying over the game then (the overlay, a chat or notification pop-up) can be in them. StintRadio does not save them. |
| Claude (Anthropic) CLI | You ask for something the engineer cannot do yet (`live.build_requests`, on by default) | Your request and StintRadio's source code, which Claude changes on a copy. |
| Claude (Anthropic) CLI | Self-improvement mode is on (`live.self_improve`, off by default), after a session | What the engineer said, your questions and his answers as text, and your lap times. Your name and the names of other drivers are taken out. For a change of the code also StintRadio's source code. The notes stay in `improve` in the data folder (the last 40 sessions). |
| Claude (Anthropic) CLI | Le Mans Ultimate, after practice or qualifying or when you say "update my setup" (`live.setup_after_runs`, on by default) | The run's lap, tyre and brake data, your notes to the engineer and the setup file. |
| YouTube (Google) | You press *Connect YouTube*, *Upload to YouTube…* or *Upload as a private draft* | You sign in on Google's own page; the video, its title and text are sent as a private draft. The access token stays in DriverDirector's data folder. |

The Claude rows do nothing without a signed-in Claude CLI.

The Kokoro and Qwen voices run on your PC and send nothing. Installing Kokoro downloads its packages from PyPI and its model from GitHub; Qwen's files you fetch yourself.

The dashboards are served only to this PC, unless you set `live.lan`; then the read-only `/race` page is reachable by
devices on your network. It contains no personal data beyond driver names the game reports.

Microphone audio is used for a question and is not saved. With `live.listen` on, the microphone is open all the time while
the coach runs, but what it hears is matched on this PC by Windows' offline speech recogniser and dropped; only the question
after the engineer's name is recorded, sent to ElevenLabs to be written out, and deleted. When a push-to-talk question starts
with the name, the few words the recogniser wrote for the name are kept in `ears_learned.json` in the data folder (and noted in
audio.log), so that it wakes on them too. What sounds like one of those is also sent to be written out, and dropped if the name
is not in it.

Recording while you drive (Studio) uses the microphone and the camera only when you tick them, and only while the recorder is on; with
*By itself* on, they are opened while it waits for a race, and nothing is saved until the recording starts. Recordings stay in the
folder you chose, or move to the one you set for finished ones. *Upload to YouTube…* sends one to your channel as a private draft, only when you press it. The recorder's OBS is controlled over a port of this PC with a new random password at every start.
