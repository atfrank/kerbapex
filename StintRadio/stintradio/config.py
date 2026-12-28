"""Settings, persisted as JSON in %APPDATA%/StintRadio."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field


def data_dir() -> Path:
    """Where settings, laps, history and cached voice live. Normally the StintRadio folder in AppData, but a process started from inside
    the Claude desktop app sees a private copy of AppData, so the same app would run on different settings and history
    depending on who launched it. STINTRADIO_DATA, or a data_dir.txt next to the stintradio package holding a folder
    path, pins one folder for every launcher."""
    pinned = os.environ.get("STINTRADIO_DATA", "").strip()
    if pinned.lower() == "off":                    # tests: use APPDATA as set, whatever data_dir.txt says
        pinned = ""
    elif not pinned:
        try:
            pinned = (Path(__file__).resolve().parent.parent / "data_dir.txt").read_text(encoding="utf-8").strip()
        except OSError:
            pinned = ""
    if pinned and pinned.lower() != "off":
        p = Path(pinned)
        p.mkdir(parents=True, exist_ok=True)
        return p
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / "StintRadio"
    p.mkdir(parents=True, exist_ok=True)
    return p


class VoiceSettings(BaseModel):
    """The ElevenLabs voice the engineer speaks with. The API key is read only from ELEVENLABS_API_KEY in the
    environment; it is never part of the settings and never saved or logged."""
    elevenlabs_voice_id: str = "JBFqnCBsd6RMkjVDRZzb"    # the voice in ElevenLabs' own examples
    elevenlabs_model: str = "eleven_multilingual_v2"     # for the fixed countdown phrases


class LiveSettings(BaseModel):
    """The race engineer and corner coach while driving (page at /; pin it in the Steam overlay over a fullscreen game)."""
    game: str = "auto"                 # auto (whichever installed sim is running) | raceroom | lmu | demo | the id of any sim adapter you added
    replay_session: str = ""           # game "replay": the recorded session (sessions\*.sqlite) the engineer replays while a game replay plays (used by Studio)
    learn: bool = True                 # False: nothing this run sees is saved (laps, corner history, memory); used for video runs
    game_dir: str = ""                 # Le Mans Ultimate install folder; blank = find it in the Steam libraries
    reference: str = "leader"          # leader: in races, the time to beat is the fastest lap anyone has set (RaceRoom), or the fastest recorded lap of your class leader (LMU) |
                                       # best: always your own best lap (or a Coach Dave lap)
    style: str = "engineer"            # engineer: race-engineer radio (lap debrief, one focus corner, race gaps), on the
                                       # straights only | countdown: a countdown before every braking point
    countdown: str = "focus"           # engineer style: focus (only the corner to work on) | all | off
    talk: str = "normal"               # how much the engineer says unprompted: quiet (urgent calls only) | normal | chatty
    brake_guide: bool = True           # the overlay window counts down the metres to the reference's braking point before each corner, with the turn
                                       # number, and says BRAKE NOW there; also on/off by radio ("hide the braking guide")
    lap_plan: bool = True              # engineer style: the coaching comes once at the start of each lap ("Alex, for the upcoming lap, try ..."), not corner by corner
    corner_guide: int = 3              # engineer style: name and describe every corner before it ("Turn three, fast right.") for this many laps
                                       # once a reference lap exists, for a driver who does not know the track yet; 0 = off
    turn_calls: bool = True            # engineer style: say the turn number before every corner ("Turn one."), numbered as in
                                       # the reference lap's corner map; also on/off by radio ("stop calling the turns")
    brake_marks: bool = True           # with the turn number, where to brake by what you can see ("Turn one, brake just after the hundred
                                       # board."): the distance board nearest the reference's braking point, worked out (no sim says which
                                       # boards are there), or what you named ("turn three, brake at the bridge"), kept per track
    brake_calls: bool = True           # the spoken braking calls: the countdown, the turn numbers and where to brake. Off silences only those; also
                                       # by radio ("stop the braking calls" / "braking calls back on"), which is kept over a restart
    briefing: bool = True              # engineer style: before each session (practice, qualifying, race) a short briefing from your earlier
                                       # runs here: the lap to beat and the corners to work on, said as advice for laps not yet driven
    coach_laps: int = 5                # engineer style: full coaching for this many laps, then only what is needed (a lap time
                                       # that changed, a big loss, a habit still there) plus a call when a corner is nailed
    driver_name: str = ""            # what the engineer calls you ("Alex, try to brake a bit later"); blank = your name in the game (RaceRoom)
    engineer_name: str = ""          # what you call the engineer; it knows this as its own name, never as yours
    throttle_cue: str = "focus"       # "throttle" where the reference gets back on the power: focus (the corner to work on and the
                                       # guide laps) | all | off
    ffb_profile: str = ""            # the RaceRoom wheel profile (ControlSet\\NAME.rcs) whose FFB Strength may be changed;
                                       # blank = the only profile with a real FFB device
    record: bool = True                # RaceRoom: write the whole live data stream to a session file (%APPDATA%\StintRadio\sessions)
    record_hz: float = 10.0            # ... this many rows a second
    ffb_advice: bool = True            # RaceRoom: say if the force feedback strength looks too high (clipping) or too low
    ask_tools: bool = True             # spoken questions: Claude may query the recorded data stream and saved laps (slower, ~10-25 s)
    listen: bool = False               # hands-free: always listen for "Hi <engineer_name>", then answer the question (Windows' offline
                                       # speech recognition; only the question itself is sent on, as with push-to-talk). Wear a headset
    listen_confidence: float = 0.55    # how sure it must be that it heard the name (0..1): lower it if you are missed, raise it if
                                       # other talk sets it off
    ptt: bool = False                  # push-to-talk: hold the button, ask the engineer something, hear the answer
    ptt_button: str = "rctrl"          # a key (f9, rctrl, space...) or a wheel button (joy1:5 = device 1, button 5)
    ptt_mode: str = "toggle"           # toggle: press once to start asking, press again to stop (hands stay on the wheel) | hold
    ptt_auto_stop: bool = True         # toggle mode stops by itself when you stop talking, so one press is enough
    ptt_max_s: float = 12.0            # toggle mode stops by itself after this many seconds
    ptt_beep: bool = True              # a short tone when recording starts (high) and stops (low)
    build_requests: bool = True        # ask for something the engineer cannot do and it is built (sandboxed round), merged if its
                                       # checks pass, and StintRadio restarts at once with it (wishes.py)
    self_improve: bool = False         # self-improvement mode: after a session the engineer looks at how he did (with Claude), tells you what he
                                       # will try, tries it, and keeps it or takes it back (selfimprove.py); also changes of the code
    setup_after_runs: bool = True      # LMU: after practice or qualifying (or "update my setup" on the radio), a new setup file
                                       # next to yours with a few changes from the run's data (setuplab.py); nothing is sent to the game
    pit_menu_write: bool = False       # LMU: a pit plan said on the radio is set in the game's pit menu (its REST API, the requests
                                       # the game's own UI makes) and read back; off: the engineer only says the plan back
    audio_out: str = ""                # where the engineer is heard: part of a sound output's name ("G325"); blank = the Windows default
    ptt_mic: str = ""                # microphone name as Windows lists it; blank = the first one found
    ptt_language: str = ""             # spoken language code for the question (en, nl); blank = detect
    radio_effect: bool = True          # team-radio sound on the engineer's calls
    lively: bool = True                # the engineer says the same call in different ways, and quicker when something happens
    natural_pacing: bool = True        # the engineer's cached phrases joined with trimmed silence and short natural pauses
                                       # (after the name, between sentences) instead of butted together
    engineer_model: str = "eleven_multilingual_v2"   # ElevenLabs model for the engineer's sentences (truest to a cloned voice)
    voice: bool = True                 # say "brake in four, three, two, one, brake, second gear" before each braking point
    countdown_from: int = 4            # seconds before the reference's braking point the countdown starts (1..6)
    speak_gear: bool = True            # after "brake", the gear the reference lap used in the corner
    short_shift: bool = True           # "short shift" where the reference changes up early out of a corner
    voice_engine: str = "windows"      # windows (offline) | kokoro (free, on this PC; install it once with
                                       # python -m stintradio kokoro install) | qwen (free, on this PC's graphics card, any
                                       # voice; see the user guide) | elevenlabs (voice.elevenlabs_voice_id;
                                       # phrases are made once with ELEVENLABS_API_KEY and cached)
    lan: bool = False                  # let other devices on the home network (a laptop) open the read-only race page /race
    radio_engine: str = ""             # voice for the engineer's sentences: kokoro | qwen | chatterbox (free, on this PC, cloned from your
                                       # countdown words) | elevenlabs | windows; blank = the same as voice_engine
    chatterbox_voice: str = ""         # a reference WAV of your voice for Chatterbox; blank = made from the countdown clips
    chatterbox_threads: int = 4        # CPU threads Chatterbox may use (low, so the game keeps its frames)
    kokoro_voice: str = "bm_george"    # Kokoro's voice: British men bm_george, bm_fable, bm_lewis, bm_daniel; British women
                                       # bf_emma, bf_isabella, bf_alice, bf_lily; American ones start with am_ and af_
    kokoro_speed: float = 1.1          # how fast Kokoro talks (0.5..2)
    kokoro_threads: int = 4            # CPU threads Kokoro may use
    qwen_voice: str = "lively"         # the recording Qwen takes its voice from: voices/<name>.wav in its folder
    voice_rate: int = 3                # Windows voice speed (-10..10)
    voice_boost_db: float = 12.0       # how much the cues are compressed and lifted (louder over the engine; 0 = as spoken)
    duck_game_db: float = 9.0          # how far the game's own volume is turned down while the engineer speaks (0 = never)
    voice_drive_db: float = 6.0        # a second stage on every cue: hard compression and soft clipping (about 5 dB louder; 0 = off)
    countdown_variety: bool = True     # vary the countdowns (full, short, just "brake") and the reminders instead of the same every lap


class RecordingSettings(BaseModel):
    """Recording while you drive (the Studio tab): a hidden OBS of KerbApex's own records the game, the overlay, your camera and the sound."""
    folder: str = ""                   # where recordings go; blank = Videos\\KerbApex in your user folder. Not a synced folder (Dropbox, OneDrive)
    move_to: str = ""                  # finished recordings are moved here, to another drive for example, when you are not driving; blank = they stay
    auto: str = "off"                  # start and stop by itself: off | race (races only) | session (practice and qualifying too)
    fps: int = Field(60, ge=24, le=120)            # frames a second; more than your screen shows only costs work
    encoder: Literal["hevc", "av1", "h264"] = "hevc"        # the graphics card's own encoder: hevc | av1 | h264
    size: Literal["4k", "1440p", "game"] = "4k"             # the picture is enlarged to this when the game's window is smaller, because YouTube
                                       # gives a larger video a much better picture; game = as large as the window
    bitrate_mbps: int = Field(0, ge=0, le=400)     # picture quality in Mbit/s; 0 = by itself: 200 for 4K, less when the drive has less room
    overlay: bool = True               # the KerbApex overlay in the picture, where it is on your screen
    mic: bool = False                  # your microphone, on a track of its own
    mic_device: str = ""               # part of its name ("Headset"); blank = the one of push-to-talk (live.ptt_mic), or else the Windows default
    mic_boost_db: int = Field(12, ge=0, le=30)     # your voice this much louder in the recording, or the car drowns it; peaks are held back
    camera: bool = False               # your camera in a box
    camera_device: str = ""            # part of its name ("C920"); blank = the first one found
    camera_corner: Literal["top-left", "top-right", "bottom-left", "bottom-right"] = "bottom-left"        # where the box is
    camera_size: float = Field(0.18, ge=0.05, le=0.6)       # its width, as a part of the picture's width
    camera_dx: int = Field(24, ge=0)               # its distance from the side, in pixels
    camera_dy: int = Field(24, ge=0)               # its distance from the top or bottom, in pixels
    minutes: int = Field(60, ge=1)     # room for a recording this long must be free before one starts
    keep_free_gb: int = Field(10, ge=1)            # recording stops when the drive has less than this left


class Settings(BaseModel):
    live: LiveSettings = Field(default_factory=LiveSettings)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    recording: RecordingSettings = Field(default_factory=RecordingSettings)
    port: int = 6420                   # next to DriverDirector (6410); LMU's own REST API is 6397

    @staticmethod
    def _current() -> Path:
        return data_dir() / "settings.json"

    def save(self) -> None:
        if os.environ.get("KERBAPEX_VIDEO"):          # a video run uses its own settings and never writes the user's
            return
        self._current().write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls) -> "Settings":
        """Last-used settings; on the very first run, the live and voice settings carried over from DriverDirector
        (where this coach used to live), else defaults."""
        try:
            return cls.model_validate_json(cls._current().read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            try:                                          # say so: settings quietly falling back to defaults changes the voice
                with open(data_dir() / "stintradio.log", "a", encoding="utf-8") as log:
                    log.write(f"settings.json could not be read ({type(e).__name__}: {str(e)[:200]}); using the DriverDirector or default settings\n")
            except OSError:
                pass
        s = cls.from_driverdirector() or cls()
        try:
            s.save()
        except OSError:
            pass
        return s

    @classmethod
    def from_driverdirector(cls, path: Path | None = None) -> "Settings | None":
        if path is None:
            path = Path(os.environ.get("APPDATA") or str(Path.home() / ".config")) / "DriverDirector" / "settings.json"
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        com = d.get("commentary") or {}
        voice = {k: com[k] for k in ("elevenlabs_voice_id", "elevenlabs_model") if com.get(k)}
        try:
            return cls(live=LiveSettings(**(d.get("live") or {})), voice=VoiceSettings(**voice))
        except ValueError:
            return None
