"""The live loop: read the car ~50x a second, build laps, keep the reference, coach each corner, and serve a small state
for the overlay page (/live), which can be pinned in the Steam overlay over a fullscreen game."""
from __future__ import annotations

import os
import random
import re
import threading
import time
from collections import deque
from dataclasses import replace
from pathlib import Path
from typing import Optional

from . import laps as LP, trackmap
from .coach import Coach
from .config import data_dir
from .reader import LiveReader

STEAM_GAME = Path("steamapps") / "common" / "Le Mans Ultimate"


def find_game_dir(configured: str = "") -> Optional[str]:
    """The Le Mans Ultimate install: the configured folder, else Steam's default library, else any library listed in
    Steam's libraryfolders.vdf."""
    if configured and (Path(configured) / "Support").is_dir():
        return configured
    roots = [Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"]
    vdf = roots[0] / "steamapps" / "libraryfolders.vdf"
    try:
        roots += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(errors="replace"))]
    except OSError:
        pass
    for r in roots:
        if (r / STEAM_GAME / "Support" / "SharedMemoryInterface").is_dir():
            return str(r / STEAM_GAME)
    return None


class LiveService:
    HZ = 50.0
    ROLL_S = 10.0

    def __init__(self, game_dir: str, cfg=None, commentary_cfg=None):
        self.game_dir = game_dir
        self.cfg = cfg
        self.commentary_cfg = commentary_cfg      # where the ElevenLabs voice id and model are set
        self.cues = None
        self.speaker = None
        self.ducker = None
        self.engineer = None
        self.radio = None
        self.watch = None
        self.snap: Optional[dict] = None
        self.gap_hist: deque = deque(maxlen=40)       # (time, gap ahead, gap behind) once a second, for the trend
        self.gaps = None
        from .jobs import JobBook
        from .memory import Memory
        self.jobs = JobBook()
        self.memory = Memory()
        self.ptt = None
        self.ears = None
        self.wording = None                           # wording.Wording when the engineer varies his lines
        self._follow_at = 0.0
        self._check_in: Optional[float] = None        # when the driver came on track in this car: the engineer says so once
        self._said_focus: set = set()
        self._said_guide: set = set()
        self._chatterbox = None
        self.unspoken: deque = deque(maxlen=4)   # (time, text) of calls the voice could not make: the overlay shows them as text
        self.coaching = True             # corner coaching on/off by voice (race calls and answers always stay on)
        self.brake_guide_on: Optional[bool] = None   # "hide the braking guide" on the radio: overrides live.brake_guide until restart
        self.brake_guide_asked: Optional[float] = None    # when an overlay window last asked for it (time.monotonic)
        self.recent_laps: dict = {}          # lap number -> the Lap just driven (last few; for the engineer's lookups)
        self.lap_log: list = []              # (lap number, time) of the laps completed this session
        self.last_sectors: list = []         # cumulative sector times of the last completed lap
        self.sector_bounds: dict = {}        # track -> [distance of sector 1 end, sector 2 end] in metres
        self.last_sector_delta: list = []    # per-sector time against the reference on the last completed lap
        self.qa: list = []
        self.wishes = None                   # wishes.Wishes: features asked for on the radio, built and put live                   # the questions asked and the answers given (newest last)
        from .ffb import FFBWatch
        self.ffb = FFBWatch()
        self._guide_from: Optional[int] = None     # the lap the corner guide began on
        self.turn_calls_on: Optional[bool] = None  # "stop calling the turns" on the radio: overrides live.turn_calls until restart
        self.brake_marks_on: Optional[bool] = None # "stop calling the braking points" on the radio: overrides live.brake_marks until restart
        from .landmarks import Landmarks
        self.landmarks = Landmarks()               # what the driver brakes by in each corner, named on the radio, per track
        from .boardlook import BoardLook
        self.board_look = BoardLook()              # "look for the braking boards": pictures of the game at each braking point
        from .racestart import RaceStart
        self.race_start = RaceStart()              # the grid and the first lap: other things are worth saying
        self._briefed: set = set()                 # corners gone through in a briefing: (track, car, corner, habit)
        self._turn_at: dict = {}                   # corner number -> session time its turn call was last made
        self._said_turn: set = set()               # (lap the corner is on, corner number) already named
        from .recall import Recall
        self.turn_recall = Recall(grow=True)                # corner number -> the lap its turn call was last heard
        self._race_check = 0.0
        self.said_text: list = []
        self.reader: Optional[LiveReader] = None
        self.recorder = None
        self.thread: Optional[threading.Thread] = None
        self.stop_flag = False
        self.lock = threading.Lock()
        self.status, self.error = "stopped", ""
        self.sample = None
        self.builder = LP.LapBuilder()
        self.coach: Optional[Coach] = None
        self.ref_info: dict = {}
        self.combo: Optional[tuple] = None
        self.rolling: deque = deque()
        self.notes: deque = deque(maxlen=8)
        self.lap_obs: list = []
        self.judged: set = set()
        self.saved: list = []
        self.replaying = False             # a test replay of a stored lap: never saved again
        self.leader: Optional[dict] = None   # the class leader being recorded (races only)
        self.leader_builder = LP.LapBuilder()
        self.leader_laps: list = []
        from .battle import Battle
        self.battle = Battle()                      # where the time goes against the car directly ahead
        self.fastest_lap: Optional[float] = None   # the quickest lap anyone has set in this race (RaceRoom's session best)
        self._leader_check = 0.0
        from .experiments import Watcher
        self.setup_watch = Watcher()               # brake bias, ABS, ... : a change starts a before/after comparison
        self.experiment = None
        self.last_experiment = ""
        self._setup_check = 0.0
        self._prop_lap = -99
        self._shift_said: dict = {}
        self._exp_busy = False
        self.wear_hist: list = []                  # (laps completed, average tyre wear 0..1) at each line crossing
        self._map_laps: dict = {}                  # (track key, car key) -> the own lap drawn when the reference has no positions
        self._map_view: Optional[dict] = None      # the last track map made (they are only remade when the id changes)
        self.rev_key, self.rev_top, self.shift_marks = None, 0.0, {}   # the rev bar: this car, its highest rpm, its best upshift per gear
        self.lap_stamp = 0                         # counts the laps finished: the time-loss halo is made again after each
        self.loss_lap: Optional[LP.Lap] = None     # the last lap finished, for the halo on the map
        from .history import CornerHistory
        from .session import SessionWatch
        self.sessions = SessionWatch()             # which session this is, a new one starting, the pit lane
        self.corner_history = CornerHistory()      # what the driver does in each corner over many sessions (the briefing is made of it)
        self.session_history = CornerHistory(memory_only=True)    # ... and the same for this session only (the overlay's "work on" list)
        self._info: Optional[dict] = None          # the game's session information with the latest reading
        from .startfuel import QualiFuel
        self.start_fuel = QualiFuel()              # fuel a lap in qualifying, and the fuel to start the race with (kept across sessions)
        from .weather import WeatherLog
        self.weather = WeatherLog()                # rain spells and the track wetness trend, from the snapshots
        from .setuplab import SetupLab
        self.setup_lab = SetupLab()                # practice/qualifying data for a new setup file (setuplab.py)
        self._setup_busy = False
        self.last_setup: dict = {}
        from .setupchange import SetupLog
        self.setup_log = SetupLog()                # changes the driver reports on the radio, compared after three clean laps
        from .leaderpace import LeaderPace
        self.leader_pace = LeaderPace()            # the race leader's clean laps, from the once-a-second list of cars
        self.pit_plan = None                       # the next stop's plan, changed by radio (pitmenu.py)
        self.pit_writer = None                     # sets the game's pit menu (LMU, live.pit_menu_write); None: the driver sets it
        if getattr(self.cfg, "pit_menu_write", False) and getattr(self.cfg, "game", "") != "replay":
            from .pitmenu import LmuMenuWriter
            self.pit_writer = LmuMenuWriter(lambda: self.snap)
        self._lap_pit = False                      # the lap in progress included the pit lane: it is not judged or saved
        from .diary import Diary
        from .tuning import Tuning
        real = self._learn() and getattr(cfg, "game", "") != "replay"
        self.diary = Diary(data_dir() / "improve" / "diary")          # what the engineer said and was asked (self-improvement mode only)
        self.tuning = Tuning(data_dir() / "improve" / "tuning.json" if real else None)
        self.turn_recall.laps = self.tuning.get("turn_laps", self.turn_recall.laps)
        self.improver = None                       # selfimprove.SelfImprove
        self._drove_at = time.monotonic()          # when a car was last being driven
        self._improve_check = 0.0
        self._brief_pending: Optional[dict] = None # a briefing is due when the car stands on the grid

    def _voice_on(self) -> None:
        """Make the clips (once; cached) and the player, if the voice is wanted."""
        c = self.cfg
        if c is None or not getattr(c, "voice", False):
            self.cues = self.speaker = None
            return
        from . import voice
        self.cues = voice.BrakeCues(c.countdown_from, c.speak_gear, variety=getattr(c, "countdown_variety", True))
        self.drive = getattr(c, "voice_drive_db", 6.0)
        if self.speaker is None:
            boost = getattr(c, "voice_boost_db", 12.0)
            folder = None
            self._chatterbox = self._make_local()
            if self._chatterbox is not None:                  # one voice: the cues are made on this PC too
                try:
                    folder = voice.make_clips_local(self._chatterbox, boost)
                except Exception as e:
                    self.error = f"{self._chatterbox.name} cues unavailable: {str(e)[:160]}"
            if folder is None and getattr(c, "voice_engine", "windows") == "elevenlabs" and self.commentary_cfg is not None:
                try:
                    folder = voice.make_clips_elevenlabs(self.commentary_cfg, boost)
                except Exception as e:                    # no key, no network: the clone's cached clips, else quiet cues
                    folder = voice.cached_eleven(boost, self.commentary_cfg.elevenlabs_voice_id)
                    self.error = (f"ElevenLabs voice unavailable, using the cached clone clips: {str(e)[:140]}" if folder
                                  else f"ElevenLabs voice unavailable, cues are silent: {str(e)[:140]}")
            if folder is None and getattr(c, "voice_engine", "windows") in ("elevenlabs", "kokoro", "qwen"):
                folder = voice.silent_folder()            # never the Windows voice when another one was asked for
            folder = folder or voice.make_clips(c.voice_rate, boost)
            from .ducking import Ducker
            self.ducker = Ducker(float(getattr(c, "duck_game_db", 0.0)), data_dir() / "duck_state.json")
            voice.OUTPUT = getattr(c, "audio_out", "")
            if getattr(c, "style", "countdown") == "engineer" and getattr(c, "radio_effect", True):
                folder = voice.radio_folder(folder)       # the engineer counts down himself: the same radio as his sentences
            self.speaker = voice.Speaker(voice.master_folder(folder, self.drive), ducker=self.ducker)
        if getattr(c, "style", "countdown") == "engineer":
            from .engineer import Engineer
            from .radio import Radio
            from .racewatch import RaceWatch
            self.engineer = Engineer(seed=random.randrange(1 << 30), driver=self._driver_name(), settle=int(getattr(c, "coach_laps", 5)), plan_mode=bool(getattr(c, "lap_plan", True)))
            self.watch = RaceWatch(getattr(c, "talk", "normal"))
            engine = self._radio_engine()
            cb = (self._chatterbox or self._make_local()) if engine in ("chatterbox", "kokoro", "qwen") else None
            self.radio = Radio(engine, self.commentary_cfg, getattr(c, "engineer_model", "eleven_flash_v2_5"),
                               getattr(c, "radio_effect", True), c.voice_rate, chatterbox=cb,
                               natural=bool(getattr(c, "natural_pacing", True)))
            self.radio.driver = self._driver_name()
            from .wording import Wording
            keep = self._learn() and not self.replaying and getattr(c, "game", "") != "replay"
            self.wording = Wording(path=data_dir() / "phrases_used.json" if keep else None) if getattr(c, "lively", True) else None
            self.engineer.book = self.wording
            if engine in ("kokoro", "qwen"):
                cb.warm()
        else:
            self.engineer = self.radio = self.watch = None

    def _radio_engine(self) -> str:
        return getattr(self.cfg, "radio_engine", "") or getattr(self.cfg, "voice_engine", "windows")

    def _make_local(self):
        """The worker of a voice made on this PC, if one was chosen: Kokoro, Qwen, or Chatterbox (its reference voice: live.chatterbox_voice,
        else made from the ElevenLabs countdown clips that already exist)."""
        c = self.cfg
        engine = self._radio_engine()
        if engine != "chatterbox":
            local = next((e for e in (engine, getattr(c, "voice_engine", "")) if e in ("kokoro", "qwen")), None)
            if local is None:
                return None
            from .radio import KokoroVoice
            if self._chatterbox is not None:
                self._chatterbox.close()
            if local == "qwen":
                from .qwen import QwenVoice
                return QwenVoice(c.qwen_voice)
            return KokoroVoice(c.kokoro_voice, c.kokoro_speed, c.kokoro_threads)
        from .radio import ChatterboxVoice, reference_clip
        from . import voice
        ref = Path(c.chatterbox_voice) if getattr(c, "chatterbox_voice", "") else None
        if ref is None and self.commentary_cfg is not None:
            try:
                ref = reference_clip(voice.eleven_dir(self.commentary_cfg.elevenlabs_voice_id,
                                                      getattr(c, "voice_boost_db", 12.0)),
                                     voice.data_dir() / "live_voice" / "chatterbox_reference.wav")
            except Exception as e:
                self.error = f"no Chatterbox reference voice: {str(e)[:120]}"
        if self._chatterbox is not None:
            self._chatterbox.close()
        return ChatterboxVoice(ref, getattr(c, "chatterbox_threads", 4))

    def _guiding(self, s) -> bool:
        """True during the corner-guide laps, when the name call carries the focus tip."""
        g = getattr(self.cfg, "corner_guide", 0)
        return g > 0 and self._guide_from is not None and s.lap - self._guide_from < g

    TURN_ETA = (3.6, 8.5)       # seconds before a corner's braking point (or 60 m before its apex) the turn number is said
    MARK_ETA = 6.0              # "Turn one, brake just after the hundred board." is longer: begun no later than this, else the number alone
    FOCUS_ETA = 5.5             # the focus call ("Turn five, brake later.") is made from here in: wait for it, it names the turn

    def _turn_step(self, s) -> None:
        """Say the turn number before each corner ("Turn one."), numbered as in the reference lap's corner map. Engineer
        style only, not in the corner-guide laps (that call already names the turn) and not in a replay (video runs)."""
        on = self.turn_calls_on if self.turn_calls_on is not None else getattr(self.cfg, "turn_calls", True)
        eng = self.engineer
        if not on or not self._brake_calls() or eng is None or self.replaying or s.speed <= 60 or self._guiding(s):
            return
        lo, hi = self.TURN_ETA[0], self.TURN_ETA[1] + self.tuning.get("turn_lead_s", 0)
        v = s.speed / 3.6
        for c in self.coach.corners:
            mark = c.brake if c.brake is not None else c.apex - 60
            ahead = (mark - s.dist) % s.track_len if s.track_len else mark - s.dist
            lap = s.lap + (1 if s.track_len and mark < s.dist else 0)      # a corner past the line belongs to the next lap
            key = (lap, c.n)
            if key in self._said_turn or not lo <= ahead / v <= hi:
                continue
            if not self.turn_recall.due(c.n, lap, c.apex, tol=50.0):       # heard within a few laps, and still the same corner
                continue
            focus_call = c.n == eng.focus and bool(eng.focus_tip) and not eng.plan_mode
            if focus_call:
                if (s.lap, c.n) in self._said_focus and eng._tip_lap.get(c.n) == eng._laps:
                    self._said_turn.add(key)              # the focus call was made just now and named it
                    continue
                if ahead / v > self.FOCUS_ETA:
                    continue                              # not yet: the focus call may come first
            where = self._brake_mark(s, c)
            if where and ahead / v <= self.MARK_ETA:
                where = ""                                # too late for the long call: it would run into the braking countdown
            elif where and not self.quiet(3.0):
                continue                                  # still in the last corner: wait for the straight while there is time
            self._said_turn.add(key)
            now = getattr(s, "t", 0.0)
            if 0 < now - self._turn_at.get(c.n, -1e9) < 15.0:         # the lap counter moved on (the grid, a new session): just said
                continue
            self._turn_at[c.n] = now
            self._radio(replace(eng.turn_call(c.n, where), said=self.turn_recall.later((c.n, lap, c.apex))))
        self._said_turn = {k for k in self._said_turn if s.lap <= k[0] <= s.lap + 1}

    def _brake_calls(self) -> bool:
        return bool(getattr(self.cfg, "brake_calls", True))

    def _set_brake_calls(self, on: bool) -> None:
        """"Stop the braking calls" on the radio: kept in the settings, so a restart (a new feature going live) does not undo it."""
        self.cfg.brake_calls = on
        if on:                                            # asked for: also what was switched off by itself
            self.turn_calls_on = self.brake_marks_on = None
            self.turn_recall.clear()
        try:
            from .config import Settings
            st = Settings.load()
            st.live.brake_calls = on
            st.save()
        except (OSError, ValueError) as e:                # it still holds until the restart
            self.error = f"braking calls: not saved ({type(e).__name__})"

    def _talking(self) -> bool:
        """The driver is asking something."""
        return self.ptt is not None and bool(getattr(self.ptt, "recording", False))

    def _advice(self, s):
        """What was already said about this track's corners in this car (advice.py), also from before a restart."""
        from .advice import Advice
        keep = self._learn() and not self.replaying and getattr(self.cfg, "game", "") != "replay"
        a = Advice(data_dir() / "advice.json" if keep else None, f"{LP.key(s.track)}|{LP.key(s.car)}")
        if self.coach:
            a.corners(self.coach.corners)
        return a

    def _brake_mark(self, s, c) -> str:
        """Where the reference brakes for this corner, by what the driver can see (landmarks.py); '' when that is not known."""
        on = self.brake_marks_on if self.brake_marks_on is not None else getattr(self.cfg, "brake_marks", True)
        if not on:
            return ""
        try:
            from .landmarks import phrase
            return phrase(self.landmarks, s.track, c)
        except Exception:                                 # the turn number is still called
            return ""

    def _look_step(self, s) -> None:
        """Pictures at the braking points while the driver has asked for them (boardlook.py); says so when they are through."""
        look = self.board_look
        if not look.active or self.replaying:
            return
        try:
            said = look.step(s, self.coach.corners, self.landmarks)
            if look.error:
                self.error, look.error = f"braking boards: {look.error}", ""
            if said:
                from .engineer import Msg
                self.turn_recall.clear()                  # the turns are named again, now with what is there
                self._radio(Msg(said, priority=1, expires=120.0, kind="answer"))
        except Exception as e:                            # must never stop the coaching loop
            look.stop()
            self.error = f"braking boards: {type(e).__name__}: {str(e)[:120]}"

    def _driver_name(self) -> str:
        """The first name the engineer uses: live.driver_name, else the player's name from the game (RaceRoom)."""
        name = (getattr(self.cfg, "driver_name", "") or "").strip()
        if not name:
            try:
                name = (self.reader.player_name() or "").strip()
            except Exception:
                name = ""
        return name.split()[0] if name else ""

    CORNER_KINDS = {"plan", "guide", "turn","focus", "habit", "debrief", "line", "praise", "shift", "experiment"}

    def quiet(self, secs: float = 3.0) -> bool:
        """True on a straight: off the brakes, and the next braking point of the reference is far enough away to say
        a `secs`-second call before it (or the car is slow, in the pits or stopped). The engineer only talks then."""
        s, c = self.sample, self.coach
        if s is None:
            return False
        if s.speed < 60:
            return True
        if s.brake > 5:
            return False
        if c is None:
            return True
        v = s.speed / 3.6
        for k in c.corners:
            if k.brake is None:
                continue
            ahead = (k.brake - s.dist) % s.track_len if s.track_len else k.brake - s.dist
            if 0 <= ahead / v < max(3.5, secs + 0.8):
                return False
            if s.track_len and 0 <= (s.dist - k.apex) % s.track_len < 100:   # still in the corner
                return False
        return True

    def _radio(self, m, gated: bool = True) -> None:
        """Make the call in the background, then queue it: said on the next straight, dropped once it is stale."""
        if self.radio is None or self.speaker is None:
            return
        if not self.coaching and m.kind in self.CORNER_KINDS:
            return
        why, raw = self.tuning.stops(m.kind, m.text), m.text
        if why:
            self.diary.muted(m.kind, why)
            return
        up = ""
        if self.engineer is not None:
            if self.wording is not None:
                from .wording import mood
                m = replace(m, text=self.wording.vary(m.text))
                up = mood(m.kind, m.text)
            m = self.engineer.address(m)
        self.said_text.append(m.text)
        sp, prio, exp, drive = self.speaker, m.priority, self.tuning.expires(m.kind, m.expires), getattr(self, "drive", 0.0)
        from . import voice
        epoch = sp.epoch
        noted = self.diary.call(m.kind, raw, m.priority) if self.diary.path is not None and m.kind not in ("answer", "ack") else None
        from .tuning import KINDS
        tuned = m.kind in KINDS

        def heard(path):
            """What to run when the clip has been played."""
            def done():
                if tuned:
                    self.tuning.heard(m.kind, raw)
                if noted is not None:
                    noted(voice._secs(path))
                if m.said is not None:
                    m.said()
            return done if tuned or noted is not None or m.said is not None else None

        def queue(path):
            if sp.epoch == epoch:               # not if the driver cut the engineer off while it was being made
                h = heard(path)
                sp.say_file(voice.master(path, drive), prio, exp, self.quiet if gated else None, m.kind, **({"heard": h} if h is not None else {}))
        self.radio.submit(m.text, queue, lambda: self.unspoken.append((time.monotonic(), m.text)), **({"mood": up} if up else {}))

    # ---- control --------------------------------------------------------------------------------------------------
    def _learn(self) -> bool:
        """False in a video run: what it sees is a race already learned from, so nothing is saved a second time."""
        return bool(getattr(self.cfg, "learn", True))

    def _open_reader(self):
        """The sim adapter for the game that is running: live.game is a sim id (raceroom, lmu, demo, or any adapter that is
        installed, see sims/) or auto (whichever sim's live data is there now)."""
        from . import sims
        return sims.open_sim(self.cfg, game_dir=self.game_dir)

    def start(self) -> dict:
        if self.thread and self.thread.is_alive():
            return {"running": True}
        if self.thread and self.thread.is_alive():          # a test replay still playing
            self.stop_flag = True
            self.thread.join(2)
        self.reader = self._open_reader()                # raises a clear error if the live data is not there
        if self.recorder is not None:
            self.recorder.close()
        self._record_on()
        try:
            self._voice_on()
        except Exception as e:                            # no voice is not a reason to lose the overlay
            self.error = f"voice off: {e}"
        self._fresh()
        self.stop_flag, self.status, self.error, self.replaying = False, "waiting", "", False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self._ptt_on()
        self._ears_on()
        w = self._wishes()
        news = w.resume() if w is not None else None
        self._improve_on()
        if news:
            from .engineer import Msg
            threading.Timer(4.0, lambda: self._radio(Msg(news, priority=0, expires=60.0, kind="answer"), gated=True)).start()
        return {"running": True}

    def _record_on(self) -> None:
        self.recorder = None
        if getattr(self.cfg, "record", True) and "recording" in getattr(self.reader, "capabilities", ()) and hasattr(self.reader, "last_frame"):
            from .recorder import Recorder
            self.recorder = Recorder(getattr(self.cfg, "record_hz", 10.0))

    def _fresh(self) -> None:
        """Nothing left over from a test replay or another game."""
        with self.lock:
            self.notes.clear()
            self.rolling.clear()
            self.judged.clear()
            self.combo, self.coach, self.ref_info, self.sample = None, None, {}, None
            self.builder = LP.LapBuilder()
            self.setup_log.new_car()

    FOLLOW_S = 5.0              # not driving: how often to look whether another game is the one running

    def _follow_game(self, driving: bool, now: float) -> None:
        """With live.game auto: when nobody is driving and another sim is the one running, change to it."""
        if driving or getattr(self.cfg, "game", "auto") != "auto":
            self._follow_at = now + self.FOLLOW_S
            return
        if now < self._follow_at:
            return
        self._follow_at = now + self.FOLLOW_S
        from .sims import registry
        c = registry.running(self.cfg)
        if c is None or c.id == getattr(self.reader, "id", ""):
            return
        reader = c.open(self.cfg, game_dir=self.game_dir)
        old, self.reader = self.reader, reader
        old.close()
        if self.recorder is not None:
            self.recorder.close()
        self._record_on()
        self._fresh()
        self.snap = self.gaps = self.leader = None
        self.gap_hist.clear()

    # ---- push-to-talk: hold the button, ask, hear the answer on the radio ---------------------------------------------
    def _ptt_on(self) -> None:
        if self.ptt is not None:
            self.ptt.stop()
            self.ptt = None
        c = self.cfg
        if self.radio is None or not getattr(c, "ptt", False):
            return
        try:
            from . import ptt
            from driverdirector.compose import ffmpeg_bin
            self.ptt = ptt.PushToTalk(ptt.Button(c.ptt_button), ptt.Recorder(ffmpeg_bin(), c.ptt_mic), self._asked,
                                      mode=getattr(c, "ptt_mode", "hold"), max_s=getattr(c, "ptt_max_s", ptt.MAX_S),
                                      beep=ptt.beeper if getattr(c, "ptt_beep", True) else None,
                                      on_start=self._interrupt, auto_stop=getattr(c, "ptt_auto_stop", True))
            self.ptt.start()
            self._make_checking()
        except Exception as e:                            # a bad button name must not stop the coach
            self.error = f"push-to-talk off: {e}"

    # ---- hands-free: "Hi Bono", then the question -----------------------------------------------------------------------
    def _ears_on(self) -> None:
        if self.ears is not None:
            self.ears.stop()
            self.ears = None
        c = self.cfg
        if self.radio is None or not getattr(c, "listen", False) or getattr(c, "game", "") == "replay":
            return
        try:
            from . import ears, ptt
            from driverdirector.compose import ffmpeg_bin
            rec = ptt.Recorder(ffmpeg_bin(), c.ptt_mic)
            self.ears = ears.Ears(rec.ff, rec.device, c.engineer_name, self._woken, self._heard,
                                  self.tuning.get("listen_confidence", c.listen_confidence), busy=lambda: self.ptt is not None and self.ptt.recording, on_maybe=self._maybe,
                                  learned=ears.Learned(data_dir() / "ears_learned.json", c.engineer_name))
            self.ears.on_near = self.diary.near
            self.ears.start()
            self.radio.submit(self._go_ahead(), lambda p: None)      # made now, so it is said at once later
        except Exception as e:
            self.error = f"listening off: {e}"

    # said in turn, so one comes back only after all the others
    CHECKING = ("Copy, checking.", "Let me look.", "One second.", "Stand by.", "Checking now.", "Let me see.", "On it.",
                "Just a moment.", "Looking at it now.", "Give me a second.", "Leave it with me.", "Bear with me.", "Good question, one moment.",
                "Having a look.", "I'll find out.", "Two seconds.", "Got that, hold on.", "Let me check that.", "Pulling it up now.", "Right, let me see.")

    def _make_checking(self) -> None:
        """Those clips are made beforehand, so the driver hears at once that the question arrived."""
        def work():
            for t in self.CHECKING:
                self.radio.make(t)
        threading.Thread(target=work, daemon=True).start()

    def _checking(self) -> None:
        from .engineer import Msg
        self._checks = getattr(self, "_checks", random.randrange(len(self.CHECKING))) + 1
        self._radio(Msg(self.CHECKING[self._checks % len(self.CHECKING)], priority=0, expires=2.0, kind="ack"), gated=False)

    def _say_answer(self, text: str) -> None:
        """An answer, begun as soon as its first sentence is made; the rest is made while that one is heard. Only with the voice
        made on this PC: a cloud voice would sound cut up and cost a request each."""
        from . import voice
        from .engineer import Msg
        parts = [p for p in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text.strip()) if p]
        if len(parts) < 2 or self.speaker is None or getattr(self.radio, "engine", "") not in ("kokoro", "qwen"):
            self._radio(Msg(text, priority=0, expires=30.0, kind="answer"), gated=False)
            return
        self.said_text.append(text)
        sp, epoch, drive = self.speaker, self.speaker.epoch, getattr(self, "drive", 0.0)

        def work():
            for i, part in enumerate(parts):
                p = self.radio.make(part) if sp.epoch == epoch else None
                if sp.epoch != epoch:                       # cut off by the driver
                    return
                if p is None:
                    self.unspoken.append((time.monotonic(), " ".join(parts[i:])))
                    return
                sp.say_file(voice.master(p, drive), 0, 30.0, None, "answer")
        threading.Thread(target=work, daemon=True).start()

    def _go_ahead(self) -> str:
        n = self._driver_name()
        return f"Go ahead, {n}." if n else "Go ahead."

    def _woken(self) -> None:
        """The driver said the engineer's name: whatever was being said stops, and the engineer answers."""
        from .engineer import Msg
        self._interrupt()
        self._radio(Msg(self._go_ahead(), priority=0, expires=4.0, kind="answer"), gated=False)

    def _interrupt(self) -> None:
        """A question is starting: stop whatever the engineer is saying and drop what was waiting to be said."""
        if self.speaker is not None:
            if getattr(self.speaker, "speaking", False):
                self.diary.cut()
            self.speaker.interrupt()

    def _heard(self, path, named: bool) -> None:
        """A question asked hands-free: the engineer stops talking and answers it."""
        self._interrupt()
        self._asked(path, named)

    def _maybe(self, path, heard: str) -> None:
        """A question after a learned spelling of the name: answered only if the transcription has the name too."""
        from .ears import named
        ears, name = self.ears, self.cfg.engineer_name

        def check(text: str) -> bool:
            ok = named(text, name) is not None
            if not ok and ears is not None and ears.learned.wrong(heard):
                ears.renew()
            return ok
        self._asked(path, True, check)

    def _learn_name(self, question: str, asked: float) -> None:
        ears = self.ears
        if ears is not None and question:
            def work():
                from .voice import play_log
                p = ears.learn(question, asked)
                if p:
                    play_log(f'the name was heard as "{p}"')
            threading.Thread(target=work, daemon=True).start()

    def _asked(self, path, wake: bool = False, check=None) -> None:
        """A recorded question: transcribe it, have Claude answer from the live facts, say the answer. `wake`: it starts with
        the engineer's name."""
        from . import ask, ask_tools
        from .engineer import Msg
        from .voice import play_log
        began, words_at = time.monotonic(), []

        def slow():
            words_at.append(time.monotonic())
            self._checking()
        try:
            from driverdirector import commentary, tts
            exe = commentary.find_claude_cli()
            if not exe:
                raise RuntimeError("the Claude CLI was not found")
            use_tools = bool(getattr(self.cfg, "ask_tools", False)) and self.recorder is not None
            client = (ask_tools.ClaudeMcpClient(exe) if use_tools else commentary.ClaudeCliClient(exe, timeout=40.0))
            ans = ask.handle(path, self, tts.cloud_key("elevenlabs"), client, getattr(self.cfg, "ptt_language", ""),
                             native_tools=use_tools, wake=wake, on_slow=slow, check=check)
            now = time.monotonic()                          # how long it took, never the words
            play_log(f"question ({'name' if wake else 'button or follow-up'}): understood {(words_at or [now])[0] - began:.1f} s, "
                     f"answered {now - began:.1f} s")
        except Exception as e:
            self.error = f"ask failed: {str(e)[:200]}"
            why = ("my link to Claude is signed out" if "signed out" in str(e) or "authenticate" in str(e).lower()
                   else "I couldn't hear that properly" if "speech" in str(e).lower() or "elevenlabs" in str(e).lower()
                   else "something went wrong on my side")
            self.diary.question("", f"Can't answer, {why}", time.monotonic() - began, failed=True)
            self._radio(Msg(f"Sorry, I can't answer right now, {why}.", priority=0, expires=30.0, kind="answer"), gated=False)
            return
        if ans is None:
            return
        if not wake:
            self._learn_name(ans.question, began)
        if ans.command == "setup":
            self._radio(Msg(self.setup_now(), priority=0, expires=30.0, kind="answer"), gated=False)
            return
        if ans.command in ("turns_on", "turns_off"):
            self.turn_calls_on = ans.command == "turns_on"
            self.turn_recall.clear()                    # asked for: every turn is named again from here
        elif ans.command in ("brakes_on", "brakes_off"):
            self._set_brake_calls(ans.command == "brakes_on")
        elif ans.command in ("marks_on", "marks_off"):
            self.brake_marks_on = ans.command == "marks_on"
            self.turn_recall.clear()
        elif ans.command:
            self.coaching = ans.command == "coaching_on"
            if self.speaker is not None and not self.coaching:
                self.speaker.interrupt()            # what was queued for the corners goes too
        text = ans.reply
        self.diary.question(getattr(ans, "question", ""), ans.reply, now - began)
        self.qa.append({"question": getattr(ans, "question", ""), "reply": ans.reply})
        if ans.job:                                   # only the fixed job shapes get through; else say so
            from .jobs import parse
            job = parse(ans.job, self.snap)
            if job is None or not self.jobs.add(job):
                text = "Sorry, I can't set that one up."
        if ans.build and self._wishes() is not None:
            more = self.wishes.request(ans.build)
            text = f"{text} {more}".strip() if more else text
        if ans.forget:
            self.memory.forget(ans.forget)
        if ans.remember:
            self.memory.remember(ans.remember)
        self._say_answer(text)

    def _setup_lab_step(self, snap, now: float) -> None:
        """Practice and qualifying laps feed the setup lab; when the run is over, a new setup file is made."""
        if self.replaying or not getattr(self.cfg, "setup_after_runs", True) or getattr(self.cfg, "game", "") == "replay":
            return
        s, lab = self.sample, self.setup_lab
        if lab.add(snap, s.speed if s else 0.0, now, s.track if s else "", s.car if s else "") == "finished":
            self.make_setup(*lab._ended)
        elif snap is None and lab.idle_finished(now):
            lab.handled = True
            self.make_setup(lab.summary(), lab.track, lab.car, lab.kind)

    def heard_setup_change(self, text: str) -> str:
        """"I changed my wing to six" on the radio: logged, and the answer; "" when it is about something else."""
        from .setupchange import COCKPIT
        changes, reply = self.setup_log.heard(text)
        exp = self.experiment
        if exp is not None and any(COCKPIT.get(c.kind) == exp.name for c in changes):
            self.experiment = None                 # the game showed this change too: one report is enough
        return reply

    def _setup_log_step(self, snap) -> None:
        """Once a second: tyres, wear and fuel for the reported setup changes, and the report when its laps are done."""
        s, c = self.sample, self.coach
        if not snap or s is None or self.replaying:
            return
        try:
            from .engineer import Msg
            corners = [(k.n, k.apex) for k in c.corners] if c else []
            for i, text in enumerate(self.setup_log.tick(s.lap, snap, self.worn_pct(snap), corners, c.ref if c else None)):
                self._radio(Msg(text, priority=1 if i == 0 else 2, expires=180.0, kind="setup"))
        except Exception as e:                           # must never stop the race calls
            self.error = f"setup log: {type(e).__name__}: {str(e)[:120]}"

    def setup_now(self) -> str:
        """Asked on the radio: a setup from the run so far."""
        lab = self.setup_lab
        if not lab.ready():
            return "I need at least three clean laps in practice or qualifying to work out a setup."
        if self._setup_busy:
            return "I'm already working on the setup."
        lab.handled = True
        self.make_setup(lab.summary(), lab.track, lab.car, lab.kind)
        return "Copy, working out the setup changes from this run."

    def make_setup(self, summary: dict, track: str, car: str, kind: str) -> None:
        if self._setup_busy:
            return
        self._setup_busy = True
        threading.Thread(target=self._setup_work, args=(summary, track, car, kind), daemon=True).start()

    def _setup_work(self, summary: dict, track: str, car: str, kind: str) -> None:
        from . import setuplab
        from .engineer import Msg
        try:
            from driverdirector import commentary
            exe = commentary.find_claude_cli()
            if not exe:
                raise RuntimeError("the Claude CLI was not found")
            src = setuplab.find_setup(Path(self.game_dir) / "UserData" / "player" / "Settings", car)
            if src is None:
                self._radio(Msg("I couldn't find your setup file for this car, so no setup changes.", priority=0,
                                expires=120.0, kind="answer"), gated=True)
                return
            mem = getattr(self, "memory", None)
            notes = mem.facts(track, car) if mem is not None else ""
            asked = " | ".join(q.get("question", "") for q in list(self.qa)[-12:] if q.get("question"))
            if asked:
                notes = (notes + "\nWhat the driver said on the radio this session: " + asked).strip()
            r = setuplab.make(summary, src, commentary.ClaudeCliClient(exe, timeout=90.0), kind, car, track, notes)
            self.last_setup = {"file": str(r["file"]) if r["file"] else "", "changes": r["changes"], "say": r["say"],
                               "from": str(src), "data": summary}
            self._radio(Msg(r["say"], priority=0, expires=300.0, kind="answer"), gated=True)
        except Exception as e:
            self.error = f"setup failed: {str(e)[:200]}"
            self._radio(Msg("Sorry, I couldn't work out the setup this time.", priority=0, expires=120.0, kind="answer"),
                        gated=True)
        finally:
            self._setup_busy = False

    def _wishes(self):
        """The builder of things asked for on the radio: only for the live engineer (not a replay or a video's copy)."""
        if not getattr(self.cfg, "build_requests", True) or self.replaying or getattr(self.cfg, "game", "") == "replay":
            return None
        if self.wishes is None:
            from .engineer import Msg
            from .wishes import Wishes

            def quit_app():
                try:
                    self.stop()
                finally:
                    os._exit(0)
            self.wishes = Wishes(lambda t: self._radio(Msg(t, priority=0, expires=60.0, kind="answer"), gated=self.status == "driving"), quit_app,
                                 idle=self.idle, on_self=lambda row: self.improver.built(row) if self.improver is not None else None)
        return self.wishes

    # ---- self-improvement mode (selfimprove.py) --------------------------------------------------------------------------
    def idle(self) -> bool:
        """Nobody has been driving for a while (a pause menu is not enough)."""
        from .selfimprove import IDLE_S
        return self.status != "driving" and time.monotonic() - self._drove_at > IDLE_S

    def _improving(self) -> bool:
        return bool(getattr(self.cfg, "self_improve", False)) and self.improver is not None

    def _improver(self):
        """The one that reviews the sessions; made once, also when the mode is off (the panel shows what it did). None in a replay or a video."""
        if self.improver is None and self._learn() and not self.replaying and getattr(self.cfg, "game", "") != "replay":
            from .engineer import Msg
            from .selfimprove import SelfImprove

            def client():
                from driverdirector import commentary
                exe = commentary.find_claude_cli()
                if not exe:
                    raise RuntimeError("the Claude CLI was not found")
                return commentary.ClaudeCliClient(exe, timeout=240.0)

            def builder():
                from . import wishes
                return self._wishes() if wishes.KDEV.is_file() and (wishes.REPO / ".git").exists() else None

            def say(text, heard):
                self._radio(Msg(text, priority=0, expires=90.0, kind="answer", said=heard), gated=self.status == "driving")
            self.improver = SelfImprove(data_dir() / "improve", self.tuning, client, say, self.idle, builder,
                                        on=lambda: bool(getattr(self.cfg, "self_improve", False)), applied=self._tuned)
        return self.improver

    def _tuned(self) -> None:
        """A tuned value changed: what is not read each time is set again."""
        from .recall import REPEAT_LAPS
        self.turn_recall.laps = self.tuning.get("turn_laps", REPEAT_LAPS)
        if self.ears is not None and self.ears.confidence != self.tuning.get("listen_confidence", self.cfg.listen_confidence):
            self._ears_on()

    def _improve_on(self) -> None:
        si = self._improver()
        if si is None:
            return
        try:
            si.check_build()
            if si.on():
                for p in si.leftovers():
                    si.session_over(p)
        except Exception as e:                            # must never keep the engineer from starting
            self.error = f"self-improvement: {type(e).__name__}: {str(e)[:120]}"

    def set_self_improve(self, on: bool) -> None:
        """Turned on or off, by radio or in the control panel; kept in the settings."""
        was, self.cfg.self_improve = bool(getattr(self.cfg, "self_improve", False)), on
        si = self._improver()
        if was and not on and si is not None:
            si.turned_off()
        try:
            from .config import Settings
            st = Settings.load()
            st.live.self_improve = on
            st.save()
        except (OSError, ValueError) as e:
            self.error = f"self-improvement: not saved ({type(e).__name__})"

    def _improve_tick(self) -> None:
        """Once a second: keeps the diary of the session, and hands it over when the drive has ended."""
        now, driving = time.monotonic(), self.status == "driving" and self.sample is not None
        if driving:
            self._drove_at = now
        if not self._improving() or self.replaying:
            self.diary.close()
            return
        if driving:
            s, snap = self.sample, self.snap
            self.diary.names([c["name"] for c in snap["cars"] if not c.get("me")] if snap else [], self._driver_name())
            if self.diary.path is None:
                kind = self._kind() if self._info else "race" if snap and snap["session"] >= 10 else "session"
                self.diary.open(kind, s.track, s.car)
                self.improver.driving_again()
        elif self.idle():
            self._diary_over()

    def _diary_over(self) -> None:
        p = self.diary.close()
        if p is not None and self._improving():
            self.improver.session_over(p)

    def stop(self) -> dict:
        if self.ptt is not None:
            self.ptt.stop()
            self.ptt = None
        if self.ears is not None:
            self.ears.stop()
            self.ears = None
        self.board_look.stop()
        self.diary.close()                                # looked at after the next start
        self.stop_flag = True
        self.status = "stopped"
        for v in {self._chatterbox, self.radio.chatterbox if self.radio is not None else None} - {None}:
            v.close()
        if self.recorder is not None:
            self.recorder.close()
        if self.ducker is not None:
            self.ducker.close()                       # the game's volume back where it was
        s = self.sample
        if s is not None and not self.replaying and self._learn():           # remembered for next time on this track and car
            self.memory.session_done(s.track, s.car, s.best_lap, max(0, s.lap - 1), bool(self.snap and self.snap["session"] >= 10))
        return {"running": False}

    # ---- loop -----------------------------------------------------------------------------------------------------
    def _loop(self) -> None:
        period = 1.0 / self.HZ
        while not self.stop_flag:
            t0 = time.perf_counter()
            try:
                smp = self.reader.sample()
                self._follow_game(smp is not None, t0)
                self._info = self.reader.session_info() if smp is not None and hasattr(self.reader, "session_info") else None
                self.step(smp)
                if self.recorder is not None and self.reader.last_frame is not None:
                    self.recorder.offer(self.reader, self.reader.last_frame)
                if self.engineer is not None and t0 - self._race_check > 1.0:
                    self._race_check = t0
                    g = self.gaps = self.reader.race_gaps()
                    if g:
                        self.gap_hist.append((t0, g[1], g[2]))
                    if g and self.sample is not None and self.sample.track_len:
                        near = self._neighbours()
                        frac = self.sample.dist / self.sample.track_len
                        for m in self.engineer.race(t0, g[0], g[1], g[2], frac, near[0], near[1]) if not self.race_start.state else ():
                            self._radio(m)
                    if self.watch is not None:
                        snap = self.snap = self.reader.race_snapshot()
                        if snap and self.sample is not None:
                            snap["start"], snap["speed"] = self.race_start.state, self.sample.speed
                        try:
                            self._setup_lab_step(snap, t0)
                        except Exception:                 # the setup lab must never stop the race calls
                            pass
                        try:
                            self.weather.update(snap)
                        except Exception:                 # the weather log must never stop the race calls
                            pass
                        try:
                            self.leader_pace.update(snap)
                        except Exception:                 # nor must the leader's laps
                            pass
                        if snap and not self.race_start.state and g and g[1] is not None and g[1] < 12 and self.sample is not None and self.sample.track_len:
                            a = self._car_ahead(snap)
                            if a is not None and not a.get("in_pits"):
                                me = snap["me"]
                                self.battle.update(snap["t"], (me["laps"], me["dist"]), (a["laps"], a["dist"]), a["name"],
                                                   self.sample.track_len)
                        self._setup_log_step(snap)
                        for m in (self.watch.update(snap) if snap else []) + self.jobs.due(snap, self.watch, self.gaps, getattr(self, "weather", None)):
                            self._radio(m)
                        if snap and self.sample is not None and not self.replaying and not self._fuel_is_set():
                            for m in self.start_fuel.update(snap, self._kind(), self.sample.track, self.sample.car,
                                                            self._race_info()):
                                self._radio(m)
                if self.engineer is not None and t0 - self._setup_check > 0.5:
                    self._setup_check = t0
                    self._watch_setup()
                if getattr(self.cfg, "reference", "best") == "leader":
                    if t0 - self._leader_check > 1.0:      # who leads the class: checked once a second
                        self._leader_check = t0
                        self.set_leader(self.reader.class_leader())
                        self.fastest_lap = self.reader.session_best()
                    if self.leader:
                        self.step_leader(self.reader.sample(self.leader["id"]))
            except Exception as e:                       # never let one bad read end the session
                self.error = f"{type(e).__name__}: {e}"
                try:                                      # the traceback, so the line that failed can be found
                    import traceback
                    with open(data_dir() / "errors.log", "a", encoding="utf-8") as f:
                        f.write(time.strftime("%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
                except Exception:
                    pass
            if t0 - self._improve_check > 1.0:
                self._improve_check = t0
                try:
                    self._improve_tick()
                except Exception as e:                    # must never stop the race calls
                    self.error = f"self-improvement: {type(e).__name__}: {str(e)[:120]}"
            time.sleep(max(0.0, period - (time.perf_counter() - t0)))

    def _use(self, ref, track: str, track_len: float, who: str = "") -> None:
        self.coach = Coach(ref, track, track_len, getattr(self.reader, "TURN_SIGN", 0)) if ref else None
        if ref is not None:
            self._learn_sectors(track, self.coach.ref)        # a reference with sector times tells where the sectors end
            if self.engineer is not None:
                self.engineer.advice.corners(self.coach.corners)
        self.ref_info = ({"source": ref.source, "time": ref.time, "corners": len(self.coach.corners),
                          **({"driver": who} if who else {})} if ref else {})

    def _reference(self, s) -> None:
        """The reference lap: in a race (reference = leader), the class leader's fastest recorded lap once there is
        one; otherwise the fastest stored lap of this car on this track (yours or Coach Dave's)."""
        lead = [l for l in self.leader_laps if LP.key(l.track) == LP.key(s.track)]
        if lead:
            best = min(lead, key=lambda l: l.time)
            return self._use(best, s.track, s.track_len, getattr(best, "driver", ""))
        self._use(LP.best(s.track, s.car), s.track, s.track_len)

    # ---- the class leader (races) ---------------------------------------------------------------------------------
    def set_leader(self, car: Optional[dict]) -> None:
        with self.lock:
            if (car or {}).get("id") != (self.leader or {}).get("id"):
                self.leader_builder = LP.LapBuilder()      # a new leader: start recording their laps afresh
            self.leader = car

    def step_leader(self, ls) -> None:
        """One reading of the class leader's car; a completed lap faster than the reference becomes the reference."""
        if ls is None:
            return
        with self.lock:
            done = self.leader_builder.add(ls)
            if done is None:
                return
            done.source = "leader"
            done.driver = (self.leader or {}).get("name", "").split("#")[0].strip()
            self.leader_laps.append(done)
            cur = self.ref_info.get("time", 1e9) if self.ref_info.get("source") == "leader" else 1e9
            if done.time < cur and self.sample is not None:
                self._use(done, self.sample.track, self.sample.track_len, done.driver)

    def step(self, s) -> None:
        """One reading (None when not driving). Separate from the thread so it can be fed recorded data in tests."""
        with self.lock:
            if s is None:
                self.status = "waiting"
                self.sample = None
                return
            self.status = "driving"
            combo = (LP.key(s.track), LP.key(s.car))
            if combo != self.combo:
                if self.combo is not None:
                    self.setup_log.new_car()
                self.combo = combo
                self._check_in = s.t
                self.builder = LP.LapBuilder()
                self.rolling.clear()
                self.judged.clear()
                self._guide_from, self._said_guide = None, set()
                self.turn_recall.clear()
                self._reference(s)
                if self.engineer is not None:
                    self.engineer.advice = self._advice(s)
            self._session_step(s)                    # a new session, or the pit lane: before this reading is used
            if not self.replaying:
                place = self.gaps[0] if self.gaps else None
                self.race_start.update(self._info, s.t, place)
                if self.race_start.lap_one_done and place and self.engineer is not None:
                    self._radio(self.engineer.lap_one(time.perf_counter(), place, self.race_start.grid_place))
            prev_lap = self.builder.lap
            done = self.builder.add(s)
            if prev_lap is not None and s.lap != prev_lap:
                self.judged = set()
            if done is not None:                     # a lap that included the pit lane is not a lap: not judged, not saved, no debrief
                pit_lap, self._lap_pit = self._lap_pit, bool(self.sessions.in_pits)
                if pit_lap:
                    self.lap_obs = [n for n in self.lap_obs if n.lap != prev_lap]
                    done = None
            if prev_lap is not None and s.lap > prev_lap:
                self.diary.lap(prev_lap, done.time if done is not None else None, self.ref_info.get("time"))
            if done is not None:
                own = [float(p.stem.split("_")[1]) for p in LP.stored_any(s.track, s.car) if p.stem.startswith("live_")]
                best_before = min(own) if own else None
                ref_time, ref_src = self.ref_info.get("time"), self.ref_info.get("source", "")
                if (self.fastest_lap and getattr(self.cfg, "reference", "best") == "leader"
                        and (not ref_time or self.fastest_lap < ref_time)):
                    ref_time, ref_src = self.fastest_lap, "fastest"       # the race's quickest lap so far, when it beats the reference
                self.lap_log.append((prev_lap, done.time))
                if not self.replaying:
                    try:
                        self.setup_log.lap_done(prev_lap, done, self.coach.ref if self.coach else None)
                    except Exception as e:               # must never stop the coaching
                        self.error = f"setup log: {type(e).__name__}: {str(e)[:120]}"
                self.recent_laps[prev_lap] = done
                for k in sorted(self.recent_laps)[:-6]:
                    del self.recent_laps[k]
                self.last_sectors = list(done.sectors)
                self.lap_stamp, self.loss_lap = self.lap_stamp + 1, done
                self._learn_sectors(s.track, done)
                self.last_sector_delta = self.sector_deltas(done.samples, s.track, final=done.time)
                if not self.replaying:
                    if self._learn():
                        self.saved.append(str(LP.save(done)))
                    if not self.coach or done.time < self.ref_info.get("time", 1e9):
                        self._reference(s)               # a new best lap becomes the reference
                if self.engineer is not None:
                    lap_notes = [n for n in self.lap_obs if n.lap == prev_lap]
                    self.lap_obs = [n for n in self.lap_obs if n.lap != prev_lap]
                    if not self.replaying and self.coach and self._learn():                 # what this lap showed goes into the history the briefings are made from
                        self.corner_history.add_lap(s.track, s.car, lap_notes, self.coach.corners, s.track_len, done.time)
                        self.session_history.add_lap(s.track, s.car, lap_notes, self.coach.corners, s.track_len, done.time)
                    lap_one = self._kind() == "race" and prev_lap <= 1 and not self.replaying
                    for m in () if lap_one else self.engineer.lap_done(done.time, ref_time, ref_src, best_before, lap_notes):
                        self._radio(m)
                    self._said_focus = set()
                    self._note_wear(prev_lap)
                    bm = None if lap_one else self._battle_call(prev_lap)
                    if bm is not None:
                        self._radio(bm)
                    self._experiment_tick(prev_lap)
                    if getattr(self.cfg, "ffb_advice", True) and not self.replaying:
                        for m in self.ffb.lap_done(self.engineer.pick):
                            self._radio(m)
            self.sample = s
            in_pit = bool(self.sessions.in_pits) and self._info is not None       # in the pit lane: no corners, no countdowns
            if getattr(self.cfg, "ffb_advice", True):
                self.ffb.add(s.speed, s.ffb)
            self.rolling.append((s.t, s.brake, s.throttle, s.speed))
            while self.rolling and s.t - self.rolling[0][0] > self.ROLL_S:
                self.rolling.popleft()
            if self.coach and self.cues and self.speaker and self.coaching and not in_pit and self.race_start.state not in ("grid", "away"):
                mode = getattr(self.cfg, "countdown", "all") if self.engineer is not None else "all"
                free = self.speaker.free() and not self._talking()          # one person: he does not talk over himself, or over the driver
                if not self._brake_calls():
                    corners = []
                elif mode == "all":
                    corners = self.coach.corners
                elif mode == "focus" and self.engineer.focus:
                    corners = [c for c in self.coach.corners if c.n == self.engineer.focus]
                else:
                    corners = []
                for clip in self.cues.due(s.dist, s.speed, s.track_len, corners, free, self.speaker.epoch):
                    self.speaker.say(clip)
                if self.engineer is not None and self.engineer.focus:
                    fc = next((c for c in self.coach.corners if c.n == self.engineer.focus), None)
                    if (fc and fc.brake is not None and s.speed > 60 and (s.lap, fc.n) not in self._said_focus
                            and not self._guiding(s)):
                        eta = ((fc.brake - s.dist) % s.track_len if s.track_len else fc.brake - s.dist) / (s.speed / 3.6)
                        if 5.5 <= eta <= 7.5 + self.tuning.get("turn_lead_s", 0):            # early enough to be said before the countdown starts
                            self._said_focus.add((s.lap, fc.n))
                            for m in self.engineer.approaching(fc.n, fc.name):
                                self._radio(m, gated=False)
                guide = getattr(self.cfg, "corner_guide", 0)
                if self.engineer is not None and guide > 0 and not self.engineer.plan_mode:
                    if self._guide_from is None:
                        self._guide_from = s.lap
                    if s.lap - self._guide_from < guide and s.speed > 60:
                        for c in self.coach.corners:
                            if (s.lap, c.n) in self._said_guide:
                                continue
                            mark = c.brake if c.brake is not None else c.apex - 60      # a corner with no braking zone
                            eta = ((mark - s.dist) % s.track_len if s.track_len else mark - s.dist) / (s.speed / 3.6)
                            if 3.6 <= eta <= 8.5:          # as soon as it is in range; a close corner is still named late
                                self._said_guide.add((s.lap, c.n))
                                tip = ""
                                if c.n == self.engineer.focus and self.engineer.focus_tip:    # the tip rides on the name
                                    tip = self.engineer.focus_tip
                                    self._said_focus.add((s.lap, c.n))
                                    self.engineer._tip_lap[c.n] = self.engineer._laps
                                self._radio(self.engineer.guide(c.n, c.look, c.brake_peak, tip))
                try:
                    self._turn_step(s)
                except Exception as e:                   # a new call must never stop the coaching loop
                    self.error = f"turn calls: {str(e)[:120]}"
                tmode =getattr(self.cfg, "throttle_cue", "focus")
                if tmode != "off":
                    guiding = guide > 0 and self._guide_from is not None and s.lap - self._guide_from < guide
                    tc = (self.coach.corners if tmode == "all" or guiding else
                          [c for c in self.coach.corners if self.engineer is not None and c.n == self.engineer.focus])
                    for clip in self.cues.throttle_due(s.dist, s.speed, s.throttle, s.track_len, tc):
                        if free:
                            self.speaker.say(clip)
                if getattr(self.cfg, "short_shift", True):
                    for clip in self.cues.shift_due(s.dist, s.speed, s.gear, s.track_len, self.coach.shifts):
                        if free:
                            self.speaker.say(clip)
            if self.coach and not in_pit:
                self._look_step(s)
                cur = LP.Lap(s.track, s.car, 0.0, "live", self.builder.cur)
                for c in self.coach.corners:
                    if c.n not in self.judged and s.dist >= c.done_at:
                        self.judged.add(c.n)
                        note = self.coach.judge(cur, c, s.lap)
                        if note:
                            self.lap_obs.append(note)            # every corner, for the engineer's patterns
                            if self.engineer is not None and self.coaching and not self.replaying and not self.engineer.plan_mode:
                                good = self.engineer.nailed(note, s.t)       # a corner done right: say so, with what was right
                                if good is not None:
                                    self._radio(good)
                        if note and not note.report:
                            note = None
                        if note:
                            self.notes.appendleft(note)
            self._brief_step(s)
            self._check_in_step(s)

    # ---- sessions, the pit lane and the briefing -------------------------------------------------------------------
    def _session_step(self, s) -> None:
        """A new session, or the car in or out of the pit lane, from the game's session information (RaceRoom)."""
        if self._info is None or self.replaying:
            return
        for ev, data in self.sessions.update(self._info, s.track, s.car):
            if ev == "new_session":
                self._new_session(s, data)
            elif ev == "pit_in":
                self._pit_in()
            elif ev == "pit_out":
                self._pit_out(data)
        if self.sessions.in_pits:
            self._lap_pit = True

    def _kind(self) -> str:
        from .session import KINDS
        return KINDS.get((self._info or {}).get("type"), "session")

    def _race_info(self) -> dict:
        i = self._info or {}
        laps = int(i.get("max_laps") or 0)
        return {"laps": laps if 0 < laps < 10_000 else 0, "minutes": (i.get("time_total") or 0) / 60.0 if laps <= 0 or laps >= 10_000 else 0}

    def _new_session(self, s, data: dict) -> None:
        """A different session begins: what belonged to the last one is forgotten, and a briefing is due."""
        from .battle import Battle
        from .engineer import Engineer
        from .experiments import Watcher
        from .history import CornerHistory
        from .racewatch import RaceWatch
        self._diary_over()
        self.session_history = CornerHistory(memory_only=True)
        self.lap_log.clear()
        self.recent_laps.clear()
        self.lap_obs = []
        self.notes.clear()
        self.judged = set()
        self.saved = []
        self._said_focus, self._said_guide, self._guide_from = set(), set(), None
        self.turn_recall.clear()
        self.wear_hist.clear()
        self.gap_hist.clear()
        self.gaps = None
        self.battle = Battle()
        self.last_sectors, self.last_sector_delta = [], []
        self.fastest_lap = None
        self.leader, self.leader_laps, self.leader_builder = None, [], LP.LapBuilder()
        self.setup_watch, self.experiment, self.last_experiment = Watcher(), None, ""
        self.builder = LP.LapBuilder()
        self.rolling.clear()
        self._lap_pit = False
        self.setup_log.new_session()
        self.leader_pace.clear()
        self.pit_plan = None                                # the driver's pit plan was for the last session
        if self.engineer is not None:
            self.engineer = Engineer(seed=random.randrange(1 << 30), driver=self._driver_name(), settle=int(getattr(self.cfg, "coach_laps", 5)), plan_mode=bool(getattr(self.cfg, "lap_plan", True)),
                                     advice=self.engineer.advice,        # what was said in practice is not news in the race
                                     book=self.wording)
            if self.radio is not None:
                self.radio.driver = self.engineer.driver
        if self.watch is not None:
            self.watch = RaceWatch(getattr(self.cfg, "talk", "normal"))
        if self.speaker is not None:
            self.speaker.interrupt()                        # whatever was waiting to be said belonged to the last session
        if not self.replaying and self._learn():
            self.corner_history.session_started(s.track, s.car)
        self._reference(s)
        self._brief_pending = {"t": s.t, "kind": data.get("kind", "session")}

    def _fuel_is_set(self) -> bool:
        """The lights are coming on or the race is on: no fuel can go in before the start any more."""
        i = self._info or {}
        return i.get("type") == 2 and (i.get("phase") or 0) >= 4

    def _pit_in(self) -> None:
        if self.engineer is None or self._kind() != "race":
            return                                          # in practice the car is in and out of the pits all the time: only understood, not said
        worn = self.worn_pct(self.snap) if self.snap else None
        from . import briefing as BR
        self._radio(BR.pit_in("race", sum(worn) / len(worn) if worn else None), gated=False)

    def _pit_out(self, data: dict) -> None:
        if self.engineer is None or self._kind() != "race" or data.get("first"):
            return
        from . import briefing as BR
        self._radio(BR.pit_out("race"), gated=False)

    def _brief_step(self, s) -> None:
        """The briefing, once, while the car stands on the grid (or in the pit lane at the start) before the first lap."""
        p = self._brief_pending
        if p is None:
            return
        if self.engineer is None or not getattr(self.cfg, "briefing", True) or s.t - p["t"] > 30.0:
            self._brief_pending = None                      # joined late, or no voice: no briefing for this session
            return
        if p["kind"] == "race" and self.race_start.state in ("away", "lap one"):
            self._brief_pending = None                      # the lights are out: too late for it
            return
        if s.lap > 1 or s.speed > 15 or s.t - p["t"] < 1.5:
            return
        self._brief_pending = None
        m = self.briefing_for(s.track, s.car, p["kind"], self._race_info(), said=True)
        if m is not None:
            self._check_in = None                           # the briefing is the check-in
            self._radio(m, gated=False)

    def _check_in_step(self, s) -> None:
        """A few seconds after coming on track in a car: the engineer is there, and says so when there is no lap to coach from yet
        (without one there are no countdowns, and a silent first lap sounds like a broken radio)."""
        if self._check_in is None or 0 <= s.t - self._check_in < 3.0:
            return
        self._check_in = None
        if self.engineer is None or self.replaying or getattr(self.cfg, "game", "") == "replay":
            return
        from .engineer import Msg
        n = f", {self.engineer.driver}" if self.engineer.driver else ""
        self._radio(Msg(f"I'm with you{n}." + ("" if self.coach else " No lap of yours in this car here yet, so give me one clean lap."),
                        priority=1, expires=20.0, kind="answer"), gated=False)

    def focus_list(self, k: int = 3) -> list:
        """The corners most worth working on, for the overlay: this session's own worst corners first (once they have been seen on two
        laps), then the ones earlier runs lost the most time in. [{n, name, loss, tip}], worst first, matched to the reference's numbers."""
        from . import briefing as BR
        s = self.sample
        if s is None or not self.coach or not s.track_len:
            return []
        out, seen = [], set()
        for p in self.session_history.pointers(s.track, s.car, k, min_laps=2) + self.corner_history.pointers(s.track, s.car, k + 2):
            if p["key"] in seen:
                continue
            seen.add(p["key"])
            c = next((c for c in self.coach.corners if str(round(c.apex / s.track_len * 100)) == p["key"]), None)
            if c is not None:
                out.append({"n": c.n, "name": c.name, "loss": round(p["loss"], 2), "tip": BR.short_tip(p)})
            if len(out) == k:
                break
        return out

    def briefing_for(self, track: str, car: str, kind: str = "race", race: Optional[dict] = None, said: bool = False):
        """The briefing for a session of this kind on this track in this car, from earlier runs only. `said`: it is for the driver now,
        so corners from a briefing already heard since StintRadio started are not gone through again."""
        from . import briefing as BR
        best = LP.best(track, car)
        target = (self.ref_info.get("time") if self.combo == (LP.key(track), LP.key(car)) else None) or (best.time if best else None)
        ptrs = self.corner_history.pointers(track, car, 3)
        told = {(LP.key(track), LP.key(car), p["key"], p.get("habit")) for p in ptrs}
        said_corners = said and kind != "race"              # a race briefing has no corners in it
        known = said_corners and bool(told) and told <= self._briefed
        if said_corners:
            self._briefed |= told
        return BR.briefing(kind, target, self.memory.last(track, car), ptrs, self.corner_history.laps(track, car), race,
                           book=self.wording if said else None, known=known,
                           place=(self.race_start.grid_place or (self.gaps[0] if self.gaps else None)) if said else None)

    def preview_briefing(self, kind: Optional[str] = None, track: Optional[str] = None, car: Optional[str] = None, say: bool = False) -> dict:
        """What the engineer would say at the start of a session now, for the track and car being driven (or the last ones): to hear
        it without driving. `say` also has it spoken."""
        if not track or not car:
            if self.sample is not None:
                track, car = self.sample.track, self.sample.car
            elif self.memory.sessions:
                track, car = list(self.memory.sessions)[-1].split("|", 1)
            else:
                return {"text": "", "error": "No track and car yet: drive a lap first, or give them."}
        kind = kind or (self._kind() if self._info else "race")
        m = self.briefing_for(track, car, kind, self._race_info() if kind == "race" else None)
        if say and m is not None and self.engineer is not None:
            self._radio(m, gated=False)
        return {"text": m.text if m else "", "track": track, "car": car, "kind": kind,
                "pointers": self.corner_history.pointers(track, car, 3), "spoken": bool(say and self.engineer is not None)}

    def replay(self, lap: LP.Lap, track_len: float, speed: float = 1.0) -> dict:
        """Play a stored lap through the coach in real time, as if driving it (to try the overlay without the game).
        The reference stays whatever is best for that car and track."""
        from .reader import Sample
        if self.thread and self.thread.is_alive():
            self.stop_flag = True
            self.thread.join(2)
        lap = lap.scaled(track_len)

        def run():
            base = 1000.0
            for n in (1, 2):                                     # lap 1 = the replayed lap; lap 2 starts as it ends
                last = lap.time if n == 2 else -1.0
                pts = lap.samples if n == 1 else lap.samples[:5]
                for i, p in enumerate(pts):
                    if self.stop_flag:
                        return
                    t = base + p[6] + (lap.time if n == 2 else 0.0)
                    self.step(Sample(t=t, lap=n, lap_start=base + (0 if n == 1 else lap.time), dist=p[0], speed=p[1],
                                     throttle=p[3], brake=p[2], steer=0.0, gear=0, rpm=0.0,
                                     x=p[4] or 0.0, z=p[5] or 0.0, delta_best=0.0, invalid=False, track=lap.track,
                                     car=lap.car, track_len=track_len, last_lap=last, best_lap=-1.0))
                    if i + 1 < len(pts):
                        time.sleep(max(0.0, (pts[i + 1][6] - p[6]) / speed))
            self.status = "stopped"

        try:
            self._voice_on()
        except Exception as e:
            self.error = f"voice off: {e}"
        self.stop_flag, self.replaying, self.combo = False, True, None
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return {"replaying": f"{lap.track} / {lap.car} {lap.time:.3f}s"}

    # ---- what the page shows --------------------------------------------------------------------------------------
    # ---- experiments: change something, then compare ----------------------------------------------------------------
    def _watch_setup(self) -> None:
        """A brake bias (or ABS, TC, engine map) change that has settled starts a before/after comparison."""
        s = self.sample
        if s is None or self.replaying or not hasattr(self.reader, "setup"):
            return
        from .experiments import Experiment
        done = s.lap - 1                                        # laps completed: the lap being driven now is not judged
        for name, old, new in self.setup_watch.update(self.reader.setup(), time.time()):
            if self.experiment is not None and self.experiment.name == name:
                self.experiment.change(new, done)
            else:
                self.experiment = Experiment(name, old, new, done)
                self._radio(self.engineer.experiment_started(self.experiment.label))

    def _experiment_tick(self, completed: int) -> None:
        """After each lap: judge a finished experiment, else suggest one, else say when to shift. Reads the session file in
        the background so the loop never waits on it."""
        rec = self.recorder
        if self.engineer is None or self.replaying or rec is None or rec.path is None or self._exp_busy:
            return
        self._exp_busy = True
        path = rec.path
        threading.Thread(target=self._experiment_work, args=(completed, path), daemon=True).start()

    def _experiment_work(self, completed: int, path) -> None:
        try:
            from . import experiments as EX, tips
            exp = self.experiment
            if exp is not None:
                if exp.ready(completed):
                    frames = tips._frames(path)
                    r = EX.evaluate(frames, exp)
                    if r["ok"]:
                        v = EX.verdict(r)
                        m = self.engineer.experiment_result(exp.label, r, v)
                        self.last_experiment = m.text
                        self._radio(m)
                        self.experiment = None
                    elif completed >= exp.lap + EX.TEST_LAPS + 3:    # still no clean laps to judge: give up quietly
                        self.experiment = None
                return
            if completed < 4:
                return
            frames = tips._frames(path)
            try:
                self.shift_marks = {p["gear"]: round(p["best_rpm"]) for p in tips.shift_plan(frames)}
            except Exception:                                        # the rev bar then shows no point; nothing else is affected
                pass
            have_bias = (self.setup_watch.stable.get("brake_bias", -1) or -1) >= 0
            base = tips.calibration(frames)
            if have_bias and base is not None and completed - self._prop_lap >= 6:
                recent = [f for f in frames if f.get("completed_laps", 0) >= completed - 4]
                direction = tips.bias_direction(tips.lock_counts(recent, base))
                if direction:
                    self._prop_lap = completed
                    self._radio(self.engineer.propose(direction))
                    return
            if completed % 3 == 0:
                for p in tips.shift_plan(frames):
                    if abs(p["your_rpm"] - p["best_rpm"]) >= 400 and completed - self._shift_said.get(p["gear"], -99) >= 8:
                        self._shift_said[p["gear"]] = completed
                        self._radio(self.engineer.shift_advice(p["gear"], p["best_rpm"], p["your_rpm"]))
                        break
        except Exception as e:                                       # advice is optional: never let it hurt the session
            self.error = f"experiments: {type(e).__name__}: {e}"
        finally:
            self._exp_busy = False

    def worn_pct(self, snap) -> Optional[list]:
        """Each tyre's wear as percent worn (the game counts down from 1; the watcher works out the direction)."""
        if not snap or not snap.get("wear"):
            return None
        if self.watch is not None:
            self.watch.tyre_wear(snap)
            down = self.watch._wear_mode
        else:
            down = sum(snap["wear"]) / 4 > 0.5
        return [round((1 - x if down else x) * 100, 1) for x in snap["wear"]]

    def _note_wear(self, lap: int) -> None:
        worn = self.worn_pct(self.snap)
        if worn:
            self.wear_hist.append((lap, sum(worn) / len(worn)))
            del self.wear_hist[:-40]

    def wear_rate(self) -> Optional[float]:
        """Percent of tyre wear per lap over the current set (the history restarts when the tyres are changed)."""
        h = self.wear_hist
        start = 0
        for i in range(1, len(h)):
            if h[i][1] < h[i - 1][1] - 3:
                start = i
        h = h[start:]
        if len(h) < 2 or h[-1][0] <= h[0][0]:
            return None
        return (h[-1][1] - h[0][1]) / (h[-1][0] - h[0][0])

    @staticmethod
    def _car_ahead(snap) -> Optional[dict]:
        cars = sorted(snap["cars"], key=lambda c: c["place"])
        mine = next((i for i, c in enumerate(cars) if c["me"]), None)
        return cars[mine - 1] if mine else None

    def _neighbours(self) -> tuple:
        """The drivers directly ahead of and behind the player, from the last snapshot ((None, None) if unknown)."""
        snap = self.snap
        if not snap:
            return None, None
        cars = sorted(snap["cars"], key=lambda c: c["place"])
        mine = next((i for i, c in enumerate(cars) if c["me"]), None)
        if mine is None:
            return None, None
        pick = lambda k: cars[k]["name"] if 0 <= k < len(cars) else None
        return pick(mine - 1), pick(mine + 1)

    def _battle_call(self, lap: int):
        """After a lap in a race: where the car ahead is taking time (or where you are quicker), said every other lap."""
        g, snap = self.gaps, self.snap
        if (self.engineer is None or self.replaying or not snap or snap["session"] < 10 or not g or g[1] is None or g[1] > 6
                or not self.coach):
            return None
        sm = self.battle.summary()
        if sm is None or not self.battle.due(lap):
            return None
        from .battle import describe
        tl = self.sample.track_len if self.sample else 0
        where = lambda seg: describe(seg, tl, self.coach.corners) if tl else f"sector {1 + int(3 * seg / 12)}"
        return self.engineer.battle(sm["name"], where(sm["worst"]), sm["loss"], where(sm["best"]), sm["gain"], sm["net"])

    def _trend(self, k: int, secs: float = 12.0) -> Optional[float]:
        """How a gap has changed over the last `secs`: negative = closing, positive = growing; None without two readings."""
        h = [x for x in self.gap_hist if x[k] is not None]
        if len(h) < 2:
            return None
        t_now, now = h[-1][0], h[-1][k]
        old = next((x for x in h if t_now - x[0] <= secs), h[0])
        return None if t_now - old[0] < 3 else round(now - old[k], 2)

    CAPTION_S = 14.0

    def caption(self) -> str:
        """The latest call that could not be spoken (no voice credits), while it is still worth reading; '' otherwise."""
        if self.unspoken and time.monotonic() - self.unspoken[-1][0] < self.CAPTION_S:
            return self.unspoken[-1][1]
        return ""

    def race_view(self) -> dict:
        """What a second screen needs during a race, in one small dict (the laptop page /race)."""
        with self.lock:
            s, snap, g = self.sample, self.snap, self.gaps
            out = {"status": self.status, "error": self.error, "radio": self.said_text[-3:], "caption": self.caption(),
                   "coaching": self.coaching, "notes": [n.text for n in list(self.notes)[:2]]}
            if s is None:
                return out
            out.update({"track": s.track, "car": s.car, "lap": s.lap, "speed": round(s.speed), "gear": s.gear,
                        "last_lap": s.last_lap, "best_lap": s.best_lap, "fastest_lap": self.fastest_lap, "invalid": s.invalid,
                        "delta": self.coach.delta(LP.Lap(s.track, s.car, 0.0, "live", self.builder.cur)) if self.coach and self.builder.cur else None,
                        "game_delta": round(s.delta_best, 3), "ref": self.ref_info,
                        "fuel": s.fuel if s.fuel >= 0 else None, "tyre_temp": [round(t) for t in s.tyre_temp] or None})
            out["map"] = {"id": self._map_key(s)[0], "dist": round(s.dist, 1), "cars": trackmap.around(snap)}
            out["rev"] = self._rev(s)
            if snap and snap.get("sector_flags") is not None:
                out["map"]["yellow"] = [f > 0 for f in snap["sector_flags"]]   # the sectors with a yellow flag out now
            out["focus"] = self.focus_list()
            if self.experiment is not None:
                out["experiment"] = f"Testing {self.experiment.label}: judging the next two clean laps"
            elif self.setup_log.view() and (self.setup_log.pending is not None or not self.last_experiment):
                out["experiment"] = self.setup_log.view()
            elif self.last_experiment:
                out["experiment"] = self.last_experiment
            if self.sectors_view():
                out["sectors"] = self.sectors_view()
            sv = self.sector_view(s)
            if sv:
                out["sector_delta"] = sv
            if snap:
                me, cars = snap["me"], sorted(snap["cars"], key=lambda c: c["place"])
                mine = next((i for i, c in enumerate(cars) if c["me"]), None)
                near = lambda k: (cars[k]["name"].split("#")[0].strip() if k is not None and 0 <= k < len(cars) else "")
                out.update({"race": snap["session"] >= 10, "place": me["place"], "field": len(cars), "class": me["cls"],
                            "penalties": me["penalties"], "in_pits": me["in_pits"], "laps_done": me["laps"],
                            "blue": me["flag"] == 6, "yellow": any(f > 0 for f in snap["sector_flags"]),
                            "wear": [round(x) for x in self.worn_pct(snap)] if snap.get("wear") else None,
                            "fuel_cap": snap["fuel_cap"]})
                if mine is not None:
                    out["ahead"], out["behind"] = near(mine - 1), near(mine + 1)
                if g:
                    out["gap_ahead"], out["gap_behind"] = g[1], g[2]
                    out["trend_ahead"], out["trend_behind"] = self._trend(1), self._trend(2)
                sm = self.battle.summary()
                if sm and self.sample and self.sample.track_len and self.coach and sm["loss"] >= 0.04:
                    from .battle import describe
                    out["losing_ahead"] = (f"{describe(sm['worst'], self.sample.track_len, self.coach.corners)}: "
                                           f"-{sm['loss']:.2f} s/lap vs {sm['name'].split('#')[0].split(' ')[0]}")
                w = self.watch
                if w is not None:
                    try:
                        use, togo = w.per_lap(), w.laps_to_go(snap)
                    except Exception:
                        use, togo = None, None
                    out["laps_to_go"] = None if togo is None else round(togo, 1)
                    if use and snap["fuel"] >= 0:
                        out["fuel_per_lap"] = round(use, 2)
                        out["fuel_laps"] = round(snap["fuel"] / use, 1)
                if snap["end_t"] > 0:
                    out["time_left"] = max(0.0, round(snap["end_t"] - snap["t"]))
            return out

    def _map_own_lap(self, s) -> Optional[LP.Lap]:
        """A whole lap of the player's with positions for this track and car (the same one from then on, so the drawing
        stays still): the newest driven this session, else the fastest stored."""
        got = self._map_laps.get(self.combo, False)
        if got:
            return got
        for n in sorted(self.recent_laps, reverse=True):
            lap = self.recent_laps[n]
            if LP.key(lap.track) == self.combo[0] and trackmap.has_positions(lap.samples):
                self._map_laps[self.combo] = lap
                return lap
        if got is False:                                     # the disk is only asked once
            try:
                found = LP.best(s.track, s.car, ("live",))
            except (OSError, ValueError, TypeError):
                found = None
            self._map_laps[self.combo] = found if found and trackmap.has_positions(found.samples) else None
        return self._map_laps[self.combo]

    def _map_source(self, s) -> tuple:
        """(id, what is drawn, samples) for the track map, best first: the reference lap's own line, an own whole lap,
        the lap being driven so far. The id changes when the drawing would, so a page fetches it only then."""
        where = f"{self.combo[0]}:{self.combo[1]}" if self.combo else ""
        ref = self.coach.ref if self.coach else None
        if ref is not None and trackmap.has_positions(ref.samples):
            return f"ref:{where}:{ref.source}:{ref.time}", "reference", ref.samples
        ref_t = f":{ref.time}" if ref is not None else ""
        own = self._map_own_lap(s) if self.combo else None
        if own is not None:
            return f"lap:{where}:{own.time}{ref_t}", "lap", own.samples
        cur = self.builder.cur
        if cur and trackmap.has_positions(cur):
            return f"learning:{where}:{self.builder.lap}:{len(cur) // 250}{ref_t}", "learning", cur
        return None, None, []

    def _rev(self, s) -> Optional[dict]:
        """Engine speed for the rev bar: now, the gear, the best point to change up in that gear (from this car's own shifts, after each lap),
        and the highest speed seen with this car."""
        rpm = getattr(s, "rpm", 0) or 0
        if rpm <= 0:
            return None
        key = (s.track, s.car)
        if self.rev_key != key:
            self.rev_key, self.rev_top, self.shift_marks = key, 0.0, {}
        self.rev_top = max(self.rev_top, rpm)
        return {"rpm": round(rpm), "gear": s.gear, "shift": self.shift_marks.get(s.gear), "max": round(self.rev_top)}

    def _map_key(self, s) -> tuple:
        """(id, source, samples) of the drawing; the id also changes after each lap, when the time-loss halo changes."""
        mid, source, samples = self._map_source(s)
        return (f"{mid}|{self.lap_stamp}" if mid else None), source, samples

    def track_map(self) -> dict:
        """The drawing behind the race page's map (fetched when the id in race_view changes): the outline, what it is
        made from, the reference's braking zones, the time lost or gained on the last lap (`loss`, seconds per stretch,
        + lost) and the sector ends (`sectors`, metres). {} until there is something to draw."""
        with self.lock:
            s = self.sample
            if s is None:
                return {}
            mid, source, samples = self._map_key(s)
            if mid is None:
                return {}
            if self._map_view is not None and self._map_view["id"] == mid:
                return self._map_view
            line = trackmap.outline(samples, s.track_len, turn_sign=getattr(self.reader, "TURN_SIGN", 0))
            if line is None:
                return {}
            loss = None
            lap = self.loss_lap
            if self.coach and lap is not None and lap.track == s.track:
                loss = trackmap.loss_profile(lap.samples, self.coach.ref_elapsed, line["from"], line["to"], line["closed"])
            self._map_view = {"id": mid, "source": source, "track": s.track, **line,
                              "zones": trackmap.braking_zones(self.coach.corners) if self.coach else [],
                              "turns": trackmap.turns(self.coach.corners) if self.coach else [],
                              "loss": loss, "sectors": list(self.sector_bounds.get(s.track) or [])}
            return self._map_view

    def _learn_sectors(self, track: str, lap) -> None:
        """Where the sectors end, in metres: the distance the lap had covered at its cumulative sector times."""
        sec = list(lap.sectors or [])
        if track in self.sector_bounds or len(sec) != 3 or not lap.samples:
            return
        pts = [(p[6], p[0]) for p in lap.samples]
        bounds = []
        for t in sec[:2]:
            i = next((k for k, (pt, _) in enumerate(pts) if pt >= t), None)
            if i is None or i == 0:
                return
            (t0, d0), (t1, d1) = pts[i - 1], pts[i]
            bounds.append(d0 + (d1 - d0) * ((t - t0) / (t1 - t0) if t1 > t0 else 0))
        self.sector_bounds[track] = bounds

    def sector_deltas(self, samples: list, track: str, final: float = None) -> list:
        """Per-sector time against the reference (negative = faster = up) for a lap in progress or just done:
        [d1, d2, d3], None for a sector not reached yet. The third needs the finished lap's time (`final`)."""
        bounds = self.sector_bounds.get(track)
        if not self.coach or not bounds or len(samples) < 20:
            return []
        rt = self.coach.rt
        cum, out = [], []
        for b in bounds:
            if samples[-1][0] < b:
                break
            i = next(k for k, p in enumerate(samples) if p[0] >= b)
            cum.append(samples[i][6] - self.coach.ref_elapsed(samples[i][0]))
        if final is not None:
            cum.append(final - (self.coach.ref.time if self.coach.ref.time else rt.elapsed(rt.length)))
        prev = 0.0
        for c in cum:
            out.append(round(c - prev, 3))
            prev = c
        return out + [None] * (3 - len(out))

    def sector_view(self, s) -> Optional[dict]:
        """Up or down in each sector against the reference: this lap so far, and the last lap."""
        bounds = self.sector_bounds.get(s.track)
        if not bounds or not self.coach:
            return None
        cur = self.builder.cur
        done = self.sector_deltas(cur, s.track)
        live = sum(1 for x in done if x is not None)
        out = {"now": done or [None, None, None], "active": min(live, 2), "last": self.last_sector_delta or None}
        if done and live < 3 and len(cur) > 20:                  # the running part of the sector in progress
            start = bounds[live - 1] if live else 0.0
            i0 = next((k for k, p in enumerate(cur) if p[0] >= start), 0)
            out["running"] = round((cur[-1][6] - self.coach.ref_elapsed(cur[-1][0]))
                                   - (cur[i0][6] - self.coach.ref_elapsed(cur[i0][0])), 3)
        return out

    def sectors_view(self) -> list:
        return [round(x, 3) for x in self.last_sectors] if self.last_sectors else []

    def state(self, behind: float = 250.0, ahead: float = 450.0, step: float = 4.0) -> dict:
        with self.lock:
            s = self.sample
            voice_err = ""
            if self.radio is not None and self.radio.errors:        # sentences that could not be made are otherwise dropped silently
                last = self.radio.errors[-1]
                voice_err = ("Voice problem: the ElevenLabs account is out of credits, so only cached phrases are spoken "
                             "(lap times, debriefs and tips need new ones)." if "quota_exceeded" in last else f"Voice problem: {last[:140]}")
            if not voice_err and self.ears is not None and self.ears.error:
                voice_err = f"Not listening for the engineer's name: {self.ears.error}"
            out = {"status": self.status, "error": self.error or voice_err,
                   "listening": self.ears is not None and self.ears.ready, "coaching": self.coaching, "ref": self.ref_info, "radio": self.said_text[-4:],
                   "radio_errors": (self.radio.errors[-3:] if self.radio is not None else []),
                   "notes": [n.__dict__ for n in list(self.notes)[:4]], "saved_laps": len(self.saved)}
            if s is None:
                return out
            if self.ffb.stats():
                out["ffb"] = self.ffb.stats()
            out.update({"track": s.track, "car": s.car, "lap": s.lap, "dist": round(s.dist, 1),
                        "speed": round(s.speed), "gear": s.gear, "brake": round(s.brake), "throttle": round(s.throttle),
                        "track_len": s.track_len, "game_delta": round(s.delta_best, 3)})
            t_now = s.t
            out["rolling"] = [[round(t - t_now, 2), round(b), round(th), round(v)] for t, b, th, v in list(self.rolling)[::2]]
            cur = self.builder.cur
            if self.coach and cur:
                lap = LP.Lap(s.track, s.car, 0.0, "live", cur)
                out["delta"] = round(self.coach.delta(lap) or 0.0, 3)
                rt = self.coach.rt
                lo, hi = s.dist - behind, s.dist + ahead
                ref_pts, k = [], lo
                while k <= hi:
                    d = k % s.track_len if s.track_len else k
                    p = rt.at(d)
                    ref_pts.append([round(k - s.dist, 1), round(p[2]), round(p[3]), round(p[1])])
                    k += step
                out["ref_window"] = ref_pts
                mine = [[round(p[0] - s.dist, 1), round(p[2]), round(p[3]), round(p[1])] for p in cur
                        if lo <= p[0] <= s.dist][::3]
                out["cur_window"] = mine
            return out
