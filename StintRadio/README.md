# StintRadio

**A race engineer on your team radio.** The engine and control panel of [KerbApex](../README.md).

StintRadio reads your sim's live data while you drive and talks to you on the straights: how the lap went, the one
corner that cost you the most and why, when to brake, which gear, how far the car ahead is, and what to do about
fuel and tyres. Ask it a question by voice and it answers from the data of the session you are in.

Supported games: **RaceRoom Racing Experience** and **Le Mans Ultimate** (Windows).

## Highlights

| | |
|---|---|
| **Lap debrief** | Lap time, the gap to the reference, and the corner that cost the most, with the measured reason ("braking about fifteen metres early"). Quiet once you are settled; it speaks when something changed. |
| **Braking countdown** | "Brake in four, three, two, one, brake, second gear", timed from your speed to the reference lap's braking points. |
| **Corner praise** | Tells you when you nailed a corner, so you know what good feels like. |
| **Race craft** | Position and gaps, the drivers around you by name, and where time is lost to the car directly ahead. |
| **Against the race leader** | Ask "compare my corner speeds and braking points with the leader": about how much minimum speed, braking distance and time you lose, and where. |
| **Pit strategy** | Ask "do I need to stop?" and get fuel and tyre projections to the flag, the mandatory window and a recommendation. |
| **Driving tips** | Brake bias direction from measured lock-ups, shift points from your car's acceleration in each gear, minimum speeds. |
| **Setup experiments** | Change brake bias, ABS, TC or engine map; the engineer compares your laps before and after and tells you to keep or revert. Tell him about a wing or spring change and he measures that too. |
| **Live dashboards** | A full dashboard for a second screen or the Steam overlay, and a read-only race page for a laptop or phone. The last data stays on screen after the race. |
| **See-through overlay** | Map, delta, next turn, braking countdown and the corners to work on, over the game in any shape. |
| **Self-improvement mode** | Off by default. After a session the engineer reviews how he did with Claude, tells you what he will try, tries it, and keeps it only if it helped. |
| **Recording and Studio** | Records your race in 4K while you drive (game, overlay, camera, separate sound tracks), moves it to another drive afterwards, and makes videos of RaceRoom replays. |
| **Voices** | Kokoro or Qwen (free, made on your PC), your ElevenLabs voice clone, or the plain Windows voice. |
| **Hands-free** | Push-to-talk on a wheel button, or just say his name. |
| **Recorded data** | Every value the game reports is saved locally (about 10 times a second) for later analysis. |

## Requirements

- Windows 10 or 11, 64-bit
- RaceRoom Racing Experience, or Le Mans Ultimate with **Enable Plugins** turned on in its settings
- Headphones or speakers; a microphone for spoken questions
- [ffmpeg](https://ffmpeg.org) for the voice clips and push-to-talk
- Optional: an [ElevenLabs](https://elevenlabs.io) key (for spoken questions, and for your cloned voice) and the Claude CLI (for free-form
  answers). Without them there are still the Kokoro, Qwen and Windows voices and everything he says by himself.
- For recording: OBS Studio and an AMD graphics card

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
talking when you are on track. To make a package or an installer yourself, see [Building](docs/BUILDING.md).

See the **[User Guide](docs/USER_GUIDE.md)** for first-run setup, the settings, and a walk through a session.

## Documentation

- [Tutorial with pictures](docs/tutorial/index.html): every screen explained (open it in a browser)
- [User Guide](docs/USER_GUIDE.md): setup, using it in a session, voice, dashboards, questions
- [Settings reference](docs/SETTINGS.md): every option and its default
- [Troubleshooting](docs/TROUBLESHOOTING.md): no voice, no data, wrong voice, laptop cannot connect
- [Privacy](docs/PRIVACY.md): what stays on your PC and what is sent where
- [Sim adapters](docs/ADAPTERS.md): add another racing sim with one file and a data contract
- [Technical reference](docs/REFERENCE.md): data recorded, MCP tools, force feedback advice
- [Building and packaging](docs/BUILDING.md): for developers
- [Changelog](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md)

## Licence and trademarks

Copyright (c) 2026 atfrank. Released under the [MIT licence](LICENSE.txt).

StintRadio is an independent product. It is not affiliated with or endorsed by Sector3 Studios, Studio 397, Motorsport Games,
Le Mans Ultimate, ElevenLabs, Anthropic or Coach Dave Academy. RaceRoom Racing Experience, Le Mans Ultimate, ElevenLabs,
Claude and Coach Dave Delta are trademarks of their respective owners.
