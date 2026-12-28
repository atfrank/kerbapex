# StintRadio technical reference

A race engineer on the team radio while you drive RaceRoom Racing Experience or Le Mans Ultimate. It reads the game's live data (read-only), compares every corner with a reference lap and talks to you on the straights.

## Install

```
python -m venv .venv
.venv\Scripts\python -m pip install -e ..\DriverDirector -e .[dev]
```

StintRadio uses DriverDirector (the folder next to it) as a library for telemetry analysis, ffmpeg and ElevenLabs. Settings and data live in `%APPDATA%\StintRadio` (or the folder named in `STINTRADIO_DATA` or `data_dir.txt`); on the first run the live and voice settings are carried over from DriverDirector. The ElevenLabs key is read only from `ELEVENLABS_API_KEY`.

Claude plugin: `claude plugin marketplace add atfrank/kerbapex` then `claude plugin install stintradio@kerbapex`.

## Commands

All start with `.venv\Scripts\python -m stintradio`:

| Command | What it does |
|---|---|
| (nothing) `[--start] [--port N] [--host A]` | The engine: dashboards, engineer, HTTP interface. `--start` starts the engineer when the game's data is there. |
| `gui` | The control panel |
| `overlay [--engine native]` | The overlay window; the engine must be running |
| `record setup \| start \| watch \| stop \| status` | The live recorder: set up once, record now, wait for races, stop, what it is doing |
| `record move \| tracks show FILE \| tracks hide FILE` | Move finished recordings; show or hide the separate sound tracks |
| `record youtube \| connect \| draft FILE \| upload FILE` | The connected channel, connect it, see the title and text, upload as a private draft |
| `studio list \| make NAME \| last [N]` | RaceRoom replays, a video of one, videos of the newest N races (`--no-coaching`: without overlay and engineer) |
| `kokoro install \| status \| say "text" out.wav [voice]` | The free voice on the processor |
| `qwen status \| record \| say "text" out.wav [voice]` | The voice on the graphics card; `record` makes the common calls beforehand |

`python -m stintradio.sims list | new | check` is for [sim adapters](ADAPTERS.md).

## HTTP interface

On `http://127.0.0.1:6420`, for this PC only (with `live.lan`, other devices get the race page and nothing else). Pages: `/`, `/race`, `/overlay`.
Read: `/api/health`, `/api/state`, `/api/race`, `/api/track`, `/api/brake`, `/api/facts`, `/api/tips`, `/api/briefing`, `/api/ffb`,
`/api/settings`, `/api/overlay`. Change: `PUT /api/settings`, `PUT /api/overlay`, `POST /api/start`, `/api/stop`, `/api/replay`,
`/api/import-coach-dave`, `/api/ffb/apply`, `/api/quit`.

## RaceRoom

The same coach works with RaceRoom Racing Experience (`live.game` auto | raceroom | lmu; auto uses whichever game is running).
It reads RaceRoom's shared memory (`$R3E`, always on, no setting to change): pedals, gear, revs, lap distance, lap and sector
times, fuel, tyre wear, position and gaps. The references are your own laps (saved while you drive); there is no class-leader
lap, because other cars' pedals are not in the memory. It also watches your force feedback output (`live.ffb_advice`) and says if the
strength looks too high (clipping) or too low; it advises, and `sr ffb` shows the change it would make. `sr ffb apply --yes` writes it into the wheel profile
(`ControlSet\NAME.rcs`, `FFB Strength` only, at most 10 % a step, dated backup first) and only while RaceRoom is closed; `live.ffb_profile` names the profile when more than one has a wheel. RaceRoom has no rain or track-wetness data, so those calls stay off.

## Recorded data and Claude (RaceRoom)

While you drive, StintRadio writes every value RaceRoom reports (~10 a second, 377 fields), all cars once a second and each
lap to a SQLite file in `%APPDATA%\StintRadio\sessions\` (`live.record`, `live.record_hz`; kept 60 days / 5 GB). The plugin's
MCP server (`python -m stintradio.mcp_server`, started by `.mcp.json`) lets Claude read it, read-only: `live`, `query` (SQL
SELECT), `list_sessions`, `schema`, `corners`, `stored_laps`, `lap_trace`, `driving_tips`. Spoken questions use the same tools through the
Claude CLI (`live.ask_tools`).

## What it does

The engine (started by the panel, `Start StintRadio.bat` or `sr start`) reads the running game's live data (Le Mans Ultimate needs **Enable Plugins** on in
its settings) and serves a page at `http://127.0.0.1:6420/`:
- **Delta:** the live gap to a reference lap.
- **Track ahead:** the next ~450 m with the reference's brake and throttle dashed, "brake in N m" before its braking
  point, and your own trace behind the car.
- **Pedals:** the last 10 seconds of brake and throttle.
- **Corner notes:** one after each corner, e.g. "Corner two: +0.35s - braked 20 m earlier, had a poor exit".

By default it talks like a **race engineer** on the team radio, only on the straights: the lap time
and delta after each lap, the corner that cost the most and why, a reminder before that corner next lap, and in races
your position and gaps (`live.style` engineer | countdown). It also **talks**: "brake in four, three, two, one, brake, second gear" before each braking point of the reference
lap, timed in seconds from your speed, and "short shift" where the reference changes up early out of a corner. The
phrases are made once in the chosen voice (`live.voice_engine`: windows, kokoro, qwen or elevenlabs) and boosted to carry over the engine.
In a **race** in Le Mans Ultimate the reference is the fastest lap recorded from the leader of your class (`live.reference`: leader | best).
Asked for it, he also compares your corners with the **race leader's** in both games (`leaderpace.py`): another car's pedals are not in the data, so
minimum speeds, braking points and time lost are worked out from its position and speed once a second, over at least three clean laps.

Over an **exclusive-fullscreen** game, show it with the Steam overlay: Shift+Tab, open the web browser, go to the
address above and pin it (adjust its opacity). Otherwise any browser window, a second screen or a phone works.

- **References:** `sr import` takes your fastest whole laps from Coach Dave Delta's local session files
  (`%LOCALAPPDATA%\CoachDaveDelta\app-*\resources\*.delta`, decoded: lap position, time, speed, pedals; no positions
  on track). Laps you drive are stored in `%APPDATA%\StintRadio\laps\`, and the fastest per car and track is the
  reference.
- **Coach:** it reuses DriverDirector's race analysis (driverdirector/driving.py): each corner is judged from the reference's braking point to
  its exit, and only measured causes are named.
- **Header (Le Mans Ultimate):** the live data layout is read from the game's own header
  (`Support/SharedMemoryInterface/InternalsPlugin.hpp`) at start. Its licence does not allow copying it, and it is
  checked against offsets verified earlier.
- **Without driving:** `sr replay "<track>" "<car>" 1 <track length m>` plays a stored lap through the coach.

