# KerbApex

**A race engineer on your team radio, and a see-through overlay over your sim.** For **RaceRoom Racing Experience**
(fully supported) and **Le Mans Ultimate** (coaching works; some newer features come to it later). Windows.

KerbApex reads your sim's live data, read-only, and talks to you on the straights like a real engineer: how the lap went, the
corner that cost you the most and why, when to brake, which gear, who is behind you and where you are losing time to the car ahead.
It speaks with a free voice made on your PC (Kokoro or Qwen), your own cloned voice (ElevenLabs), or the plain Windows voice. Nothing is sent to
the game unless you switch it on or confirm it (Le Mans Ultimate's pit menu, RaceRoom's force-feedback strength).

**New here? Open the [illustrated tutorial](StintRadio/docs/tutorial/index.html)** (download the repository and open the file in a browser): every
screen, with numbered explanations.

![The KerbApex overlay over a lap: the track map, delta, sector chips, the next turn and the three corners to work on](StintRadio/docs/images/overlay-default.png)

## What you get

| | |
|---|---|
| **Race engineer** | Lap debriefs, the corner losing the most time and the habit behind it, braking countdowns, "nailed it" calls, race gaps and the drivers around you by name, pit strategy answers, driving tips, setup experiments (brake bias and more, with a before/after verdict). Quiet after your first laps, speaking up when something is worth saying. |
| **Talk to him** | One press of a wheel button, or hands-free: "Hi Sam, how much fuel do I have left?" Ask about fuel, tyres, damage, gaps, other drivers' times, your pit plan, or how your corner speeds and braking points compare with the race leader's. Give him jobs ("tell me when it rains"), tell him about a setup change and he measures it over three laps. |
| **Briefing and pits** | A short briefing before each session, built from your earlier runs here (the lap to beat and the corners to work on), said as advice for laps you have yet to drive. It knows when you are in the pit lane and when a new race starts. |
| **See-through overlay** | A real transparent window over RaceRoom (windowed or borderless): live track map with the cars around you, your delta, sector up/down chips, the **next turn** (number, distance, what it is like, gear), a countdown to the braking point, and the **three corners to work on**. Any shape, any size, any corner, saved. |
| **Dashboards** | A full dashboard for a second screen, and a read-only race page for a laptop or phone on your network. They keep the last data on screen when the race ends. |
| **Recording** | Record your race in 4K while you drive: game, overlay, camera and separate sound tracks, through a hidden OBS that uses the graphics card's encoder. By itself with every race if you like, moved to another drive afterwards, and uploaded as a private YouTube draft when you press the button. From the **Studio** tab (needs OBS and an AMD graphics card). |
| **Studio** | Turn a RaceRoom replay into a finished video: the replay is played in the game, cameras are cut automatically (cockpit main picture, other views in a box), recorded through OBS and given a title card and fades. Optional private YouTube draft. From the **Studio** tab; runs from the source download (needs OBS and ffmpeg). |
| **Control panel** | One window to start and stop everything, change settings, shape the overlay, read logs, run the checks. |

![The KerbApex control panel](StintRadio/docs/images/panel.png)

## Any sim

The sim and the tool meet at a small, versioned **data contract**. RaceRoom and Le Mans Ultimate are adapters; adding another sim is one
Python file dropped in a folder (no changes to KerbApex), and the features that sim can feed switch on by themselves. See
[Sim adapters](StintRadio/docs/ADAPTERS.md).

## Install

KerbApex runs from the source download for now; there is no installer to download yet. You need Windows 10 or 11,
[Python](https://www.python.org) 3.11 or newer and [ffmpeg](https://ffmpeg.org) (`winget install Gyan.FFmpeg`). Get the code (green **Code** button, or
`git clone`), then in its folder:

```
cd DriverDirector
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
cd ..\StintRadio
python -m venv .venv
.venv\Scripts\python -m pip install -e ..\DriverDirector -e .[dev]
```

Then double-click **Start KerbApex.bat** in the `StintRadio` folder and press **Start everything**. The engineer waits for the game and starts
talking when you are on track. To make a package or an installer yourself, see [Building](StintRadio/docs/BUILDING.md).

**The game:** RaceRoom needs nothing. In Le Mans Ultimate turn **Enable Plugins** on in its settings and restart it once.

**The voice:** `python -m stintradio kokoro install` (with `.venv\Scripts\python`, about 0.5 GB) gives a free voice made on your PC; then choose `kokoro` in Settings.
With an [ElevenLabs](https://elevenlabs.io) key in the `ELEVENLABS_API_KEY` environment variable he can speak in your own voice, and you can ask
questions aloud (your speech is written out by ElevenLabs). Free-form questions are answered by the
[Claude CLI](https://claude.com/claude-code) if you have it; everything else works without it.

Not sure everything is in place? **Tools > Check my setup** says what is missing and how to fix it.

## Documentation

[Tutorial with pictures](StintRadio/docs/tutorial/index.html) · [User guide](StintRadio/docs/USER_GUIDE.md) · [Settings](StintRadio/docs/SETTINGS.md) · [Troubleshooting](StintRadio/docs/TROUBLESHOOTING.md) ·
[Privacy](StintRadio/docs/PRIVACY.md) · [Sim adapters](StintRadio/docs/ADAPTERS.md) · [Technical reference](StintRadio/docs/REFERENCE.md) · [Building](StintRadio/docs/BUILDING.md) ·
[Changelog](StintRadio/CHANGELOG.md)

## Privacy

Everything runs on your PC. There is no account and no telemetry. The only things that leave it are what you switch on or ask for: the engineer's
sentences (ElevenLabs voice only) and your spoken questions to ElevenLabs, questions with some session facts to the Claude CLI you are signed in to,
and the videos you upload to YouTube. See the [privacy page](StintRadio/docs/PRIVACY.md).

## Also in this repository

- **[DriverDirector](DriverDirector/)** (the engine behind **Studio**): an automated replay director. It picks a replay and a driver, plans the camera work,
  records through OBS and produces the finished video with commentary and music. StintRadio uses it as a library.
- **Claude Code plugins** (`claude plugin marketplace add atfrank/kerbapex`): `stintradio` (control the engineer from a chat),
  `driverdirector`, `remotedisplay` (a virtual monitor, so a remote PC keeps its resolution when the real one is off), and `kerbapex-dev` (a debugger and sandboxed self-improvement rounds: `python dev-plugin/scripts/kdev.py doctor`).

## Not affiliated

KerbApex is an independent project. It is not affiliated with or endorsed by Sector3 Studios, Studio 397, Motorsport Games,
ElevenLabs, Anthropic or Coach Dave Academy. RaceRoom Racing Experience, Le Mans Ultimate, ElevenLabs, Claude and Coach Dave Delta are
trademarks of their owners. API keys are read only from environment variables; none are stored in this repository.

## Licence

MIT, see [LICENSE](LICENSE).
