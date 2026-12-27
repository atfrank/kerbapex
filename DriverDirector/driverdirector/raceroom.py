"""RaceRoom Racing Experience: replay library, game control, recording and finishing.

RaceRoom has no replay API. What it offers instead, all verified live on 2026-10-26:

* `ReplayData/*.Vcr` files whose header carries the metadata (track, session, car, duration, finish, player);
* the game's own replay screen: pick a replay from the menu list (film icon, the search box filters by file name),
  then keys: Space play/pause, Insert driving cams, Home onboard, Page Down external, End cycle external, Page Up chase,
  H hides the replay bar, Esc leaves the replay;
* `UserData/Player1/SessionReports/*.json` (since 24 Oct 2026) with the lap times, positions, weather and time of day.

The mode records the replay in real time through OBS while cycling the camera groups, then adds an opening title and
fades. There is no race data in the picture (the game's shared memory is not filled during a replay), and no commentary.
Nothing here touches the game unless a method that says so is called; reading the library never does.
"""
from __future__ import annotations

import bisect
import ctypes
import json
import os
import random
import re
import unicodedata
import struct
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .config import RaceRoomSettings

# ---- library --------------------------------------------------------------------------------------------------------
GAME_DIR = Path("My Games") / "SimBin" / "RaceRoom Racing Experience"


def game_data_dir() -> Path:
    """The folder with ReplayData and UserData (it follows Documents, which OneDrive may move)."""
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    cands = [Path(os.environ[v]) / "Documents" for v in ("OneDriveConsumer", "OneDrive") if os.environ.get(v)]
    cands += [home / "OneDrive" / "Documents", home / "Documents"]
    for c in cands:
        if (c / GAME_DIR).is_dir():
            return c / GAME_DIR
    raise FileNotFoundError("RaceRoom's data folder (Documents\\My Games\\SimBin\\RaceRoom Racing Experience) not found")


@dataclass
class ReplayInfo:
    path: Path
    name: str                         # file name without .Vcr: what the game's list shows and its search matches
    track: str = ""
    layout: str = ""
    session: str = ""                 # Practice | Qualifying | Race ... as the game names it
    race_mode: str = ""               # e.g. Leaderboard Challenge, Race
    car: str = ""
    car_class: str = ""
    driver: str = ""
    duration: float = 0.0             # seconds
    finish: int = 0
    players: int = 0
    timestamp: int = 0                # epoch seconds when the recording began
    all_time_best: bool = False
    meta: dict = field(default_factory=dict)

    @property
    def date(self) -> str:
        return datetime.fromtimestamp(self.timestamp).strftime("%Y-%m-%d") if self.timestamp else ""

    def as_dict(self) -> dict:
        return {"name": self.name, "track": self.track, "layout": self.layout, "session": self.session,
                "race_mode": self.race_mode, "car": self.car, "car_class": self.car_class, "driver": self.driver,
                "duration": round(self.duration, 1), "finish": self.finish, "players": self.players,
                "date": self.date, "size_mb": round(self.path.stat().st_size / 1048576, 1),
                "all_time_best": self.all_time_best}


def read_header(path: str | Path) -> dict:
    """The key/value strings at the start of a .Vcr file, plus `_driver` (the recorded driver's full name)."""
    with open(path, "rb") as f:
        b = f.read(16384)
    i = b.find(b"\x09\x00\x00\x00car_class")
    if b[:4] != b"IRSR" or i < 0:
        raise ValueError(f"not a RaceRoom replay: {path}")
    out: dict = {}
    while i + 8 <= len(b):
        n = struct.unpack_from("<I", b, i)[0]
        if not 1 <= n <= 64:
            break
        j = i + 4 + n
        if j + 4 > len(b):
            break
        m = struct.unpack_from("<I", b, j)[0]
        if m > 512:
            break
        try:
            out[b[i + 4:j].decode("ascii")] = b[j + 4:j + 4 + m].decode("utf-8")
        except UnicodeDecodeError:
            break
        i = j + 4 + m
    m = re.search(rb"[\x00-\x20]([A-Z][A-Za-z.'\-]+ [A-Z][A-Za-z.'\- ]{1,28}?)[\x01-\x20][A-Z]", b[i:i + 80])
    out["_driver"] = m.group(1).decode("ascii", "replace") if m else ""
    return out


def _num(v, cast=float, default=0):
    try:
        return cast(v)
    except (TypeError, ValueError):
        return default


def replay_info(path: str | Path) -> ReplayInfo:
    p = Path(path)
    h = read_header(p)
    return ReplayInfo(
        path=p, name=p.stem, track=h.get("track_name", ""), layout=h.get("track_layout", ""),
        session=h.get("session", ""), race_mode=h.get("race_mode", ""), car=h.get("car_model", ""),
        car_class=h.get("car_class", ""), driver=h["_driver"], duration=_num(h.get("duration"), float, 0.0),
        finish=_num(h.get("finish_position"), int, 0), players=_num(h.get("player_count"), int, 0),
        timestamp=_num(h.get("timestamp"), int, 0), all_time_best=p.stem.startswith("AllTimeBest"), meta=h)


def list_replays(folder: Path | None = None, include_best: bool = True) -> list[ReplayInfo]:
    """Every replay in the library, newest first."""
    d = folder or game_data_dir() / "ReplayData"
    out = []
    for p in d.glob("*.Vcr"):
        try:
            r = replay_info(p)
        except (OSError, ValueError):
            continue
        if include_best or not r.all_time_best:
            out.append(r)
    out.sort(key=lambda r: (r.timestamp or r.path.stat().st_mtime), reverse=True)
    return out


def find_replay(query: str, replays: list[ReplayInfo] | None = None) -> ReplayInfo:
    """One replay by (part of) its name; an exact name wins. Raises if none or several match."""
    rs = replays if replays is not None else list_replays()
    q = query.lower().removesuffix(".vcr")
    exact = [r for r in rs if r.name.lower() == q]
    hits = exact or [r for r in rs if q in r.name.lower()]
    if len(hits) != 1:
        raise LookupError(f"{len(hits)} replays match {query!r}" + (": " + ", ".join(r.name for r in hits[:5]) if hits else ""))
    return hits[0]


@dataclass
class SessionReport:
    path: Path
    data: dict

    @property
    def weather(self) -> dict:
        return {**self.data.get("weather", {}), "mood": self.data.get("track", {}).get("mood", ""),
                "time_of_day": self.data.get("track", {}).get("timeOfDay", "")}

    def driver(self, name: str = "") -> dict | None:
        ds = self.data.get("drivers", [])
        last = name.split()[-1].lower() if name else ""
        return (next((d for d in ds if last and d.get("name", "").lower().endswith(last)), None)
                or next((d for d in ds if d.get("isPlayer")), None))


def find_report(info: ReplayInfo, folder: Path | None = None) -> Optional[SessionReport]:
    """The session report written when this replay's session ended (same track, finished shortly after it began)."""
    d = (folder or game_data_dir()) / "UserData" / "Player1" / "SessionReports"
    if not d.is_dir() or not info.timestamp:
        return None
    for p in sorted(d.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        dt = data.get("createdAt", 0) - info.timestamp
        if data.get("track", {}).get("trackName") == info.track and 0 <= dt <= info.duration + 900:
            return SessionReport(p, data)
    return None


def lap_text(ms: int) -> str:
    return f"{ms // 60000}:{ms % 60000 / 1000:06.3f}" if ms and ms > 0 else ""


# ---- camera plan ----------------------------------------------------------------------------------------------------
# The replay's own camera keys (scan code, extended); pressing a key again moves to the next camera of that kind.
CAMERA_KEYS = {"driving": "INS", "onboard": "HOME", "external": "PGDN", "cycle": "END", "chase": "PGUP"}


# How many cameras a key steps through. The replay bar's Select Camera list names them all (read 2026-10-27): Onboard 1-10,
# Driving Nose/Hood/Cockpit/Chase, External Static/Aerial/Action/TV, Free cameras (moving with car, attached, free flight).
# Switching to a group starts at its first camera and every further press moves to the next. External and chase (Page Up =
# the driving group's Chase, no longer used: chase views are left out) are one view each; the End key cycles the four external cameras.
CAMERA_VARIANTS = {"driving": 3, "onboard": 10, "cycle": 4, "external": 1, "chase": 1}
# The first onboard cameras look down an empty track from the car; from the third press on they show wheels and bodywork.
CAMERA_FIRST = {"onboard": 3}
# The driving group, in the order Insert steps through it (tested 2026-10-28; not the order the replay bar lists them):
# 1 Hood, 2 Nose, 3 Chase, 4 Cockpit, then round again. Chase is never a shot, it only flashes by on the way to the cockpit.
DRIVING_CAMERAS = 4
CAMERA_ANGLES = {"driving": [4]}                # the Cockpit only: the view from inside the car (the Hood view is outside it)


@dataclass
class Cue:
    t: float                          # seconds into the recording
    group: str
    key: str
    presses: int = 1                  # presses of the key, to reach this camera of the group


def inset_angles(cfg: RaceRoomSettings) -> dict[str, list[int]]:
    """The cameras the box may use, per group: every one but the main picture's own (the cockpit, when the main is the
    driving group)."""
    out = {g: list(a) for g, a in (cfg.inset_angles or {}).items()}
    if (cfg.main_weights or {}).get("driving", 0) > 0:
        mine = CAMERA_ANGLES.get("driving") or []
        out["driving"] = [a for a in out.get("driving", [1, 2, 3]) if a not in mine]
    return out


def camera_plan(duration: float, cfg: RaceRoomSettings, seed: int = 1, weights: dict | None = None,
                angles: dict | None = None) -> list[Cue]:
    """Camera changes across `duration` seconds: weighted groups, shots of about shot_s, never the same group twice in a row
    (unless it is the only one), the opening on an external camera. A group deals out its angles in shuffled rounds, so an
    angle comes back only after all the others of its group were used; a group with a single view (external, chase) cannot
    vary, so it is kept out of the next few shots after each use."""
    rng = random.Random(seed)
    own = angles or {}                            # a plan's own choice of cameras in a group (the box: see inset_angles)
    groups = {g: w for g, w in (weights or cfg.weights).items() if w > 0 and g in CAMERA_KEYS and (g not in own or own[g])}
    if not groups:
        raise ValueError("every camera group has weight 0")
    angles = {g: list(own[g]) if g in own else
              CAMERA_ANGLES.get(g) or list(range(CAMERA_FIRST.get(g, 1), CAMERA_VARIANTS.get(g, 1) + 1)) for g in groups}
    bags: dict[str, list[int]] = {g: [] for g in groups}
    last_angle: dict[str, int] = {}

    def deal(g: str) -> int:
        if not bags[g]:
            bag = angles[g][:]
            rng.shuffle(bag)
            if len(bag) > 1 and bag[-1] == last_angle.get(g):       # the next round must not open on the angle just shown
                bag[0], bag[-1] = bag[-1], bag[0]
            bags[g] = bag
        last_angle[g] = bags[g].pop()
        return last_angle[g]

    cues: list[Cue] = []
    t = 0.0
    while t < duration - cfg.min_shot:
        recent = [c.group for c in cues[-4:]]
        pool = {g: w for g, w in groups.items() if g != (recent[-1] if recent else "")
                and not (len(angles[g]) == 1 and g in recent)} or {g: w for g, w in groups.items() if len(angles[g]) > 1} or groups
        g = "external" if not cues and "external" in groups else rng.choices(list(pool), list(pool.values()))[0]
        cues.append(Cue(round(t, 2), g, CAMERA_KEYS[g], deal(g)))
        t += max(cfg.min_shot, cfg.shot_s * rng.uniform(0.8, 1.2))
    return cues


# ---- window, keys and clicks ----------------------------------------------------------------------------------------
if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetProcessDPIAware()                   # real pixels (3440x1440), not the scaled desktop
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    gdi32.GetPixel.restype = wintypes.DWORD
    gdi32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]

SCAN = {"ESC": 0x01, "1": 0x02, "2": 0x03, "3": 0x04, "H": 0x23, "SPACE": 0x39, "F1": 0x3B, "NUMPLUS": 0x4E,
        "NUMMINUS": 0x4A, "PGUP": (0x49, True), "PGDN": (0x51, True), "LEFT": (0x4B, True), "RIGHT": (0x4D, True),
        "UP": (0x48, True), "DOWN": (0x50, True), "INS": (0x52, True), "HOME": (0x47, True), "END": (0x4F, True),
        "ENTER": 0x1C, "BACKSPACE": 0x0E, "CTRL": 0x1D, "SHIFT": 0x2A}


class _KB(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KB), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


class GameError(RuntimeError):
    pass


class RecordingLost(RuntimeError):
    """OBS stopped recording while the replay was playing."""


class SpaceError(RuntimeError):
    """Not enough room on the video drive."""


class RaceRoomGame:
    """Finds the RaceRoom window and drives it with real key presses and clicks. The window must be in front for any
    input, so every method brings it forward first and refuses to send input if it cannot."""

    # positions on the menu screens as fractions of the window (measured on a 3440x1440 window)
    LOGO = (0.225, 0.085)                         # the RaceRoom logo: back to the main menu from any page
    ICON_REPLAYS = (0.797, 0.083)                 # film icon in the top bar of the menu
    SEARCH = (0.509, 0.083)                       # the replay list's search box
    FIRST_PLAY = (0.199, 0.2023)                   # play arrow of the first row (measured 2026-11-03 after a game update moved it left)

    def __init__(self, process: str = "RRRE64.exe", window_mode: int | None = 2):
        self.process = process
        self.window_mode = window_mode               # the display mode the menu positions were measured in; None: leave as is
        self.hwnd = None
        self.driving_at: Optional[int] = None         # the driving camera the game shows now; None when another group is on
        self.group_at: Optional[str] = None           # the camera group last switched to (None: the game's own start camera)

    # -- window
    def running(self) -> bool:
        out = os.popen(f'tasklist /FI "IMAGENAME eq {self.process}" /NH').read()
        return self.process.lower() in out.lower()

    def find_window(self):
        pids = {int(x) for x in os.popen(
            f'powershell -NoProfile -c "(Get-Process {Path(self.process).stem}).Id"').read().split()}
        found = []
        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(h, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(h):
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(h, buf, 256)
                if "RaceRoom" in buf.value:
                    found.append(h)
            return True
        user32.EnumWindows(proc(cb), 0)
        self.hwnd = found[0] if found else None
        if not self.hwnd:
            raise GameError("the RaceRoom window was not found (is the game running?)")
        return self.hwnd

    def front(self) -> bool:
        h = self.hwnd or self.find_window()
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)
            time.sleep(0.8)
        if not self._large(h):
            user32.ShowWindow(h, 3)               # SW_MAXIMIZE: restoring a window can leave it small, and every click place is a fraction of it
            time.sleep(1.0)
        if user32.GetForegroundWindow() != h:
            user32.keybd_event(0x12, 0, 0, 0)     # a tap of Alt lets SetForegroundWindow through
            user32.keybd_event(0x12, 0, 2, 0)
            user32.SetForegroundWindow(h)
            time.sleep(0.4)
        return user32.GetForegroundWindow() == h

    @staticmethod
    def _large(h) -> bool:
        """The window covers most of the screen (the replay list and menus are laid out for that)."""
        r = wintypes.RECT()
        user32.GetClientRect(h, ctypes.byref(r))
        return r.right >= 0.85 * user32.GetSystemMetrics(0)

    @staticmethod
    def _hung_game(title: str) -> bool:
        """Windows' stand-in for a game that is busy (loading a replay at Ultra can take a while): it has the focus,
        under the game's own title with "(Not Responding)" added, until the game answers again."""
        return "RaceRoom" in title and "Not Responding" in title

    def need_front(self) -> None:
        tries, busy_until = 0, time.monotonic() + 180
        while True:                               # OBS, a notification or another window may grab the focus for a moment
            if self.front():
                return
            who = ctypes.create_unicode_buffer(200)
            user32.GetWindowTextW(user32.GetForegroundWindow(), who, 200)
            tries += 1
            if tries >= 12 and not (self._hung_game(who.value) and time.monotonic() < busy_until):
                raise GameError(f"could not bring RaceRoom to the front (another window has focus: {who.value!r})")
            time.sleep(1.0)

    def client_rect(self) -> tuple[int, int, int, int]:
        h = self.hwnd or self.find_window()
        r = wintypes.RECT()
        user32.GetClientRect(h, ctypes.byref(r))
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(h, ctypes.byref(pt))
        return pt.x, pt.y, r.right, r.bottom

    # -- input
    def press(self, name: str, hold: float = 0.08) -> None:
        self.need_front()
        code = SCAN[name]
        ext = False
        if isinstance(code, tuple):
            code, ext = code
        flags = 0x0008 | (0x0001 if ext else 0)    # KEYEVENTF_SCANCODE (| EXTENDEDKEY)
        for f in (flags, flags | 0x0002):
            inp = _INPUT(type=1, ki=_KB(0, code, f, 0, 0))
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
            time.sleep(hold)

    def camera(self, cue) -> None:
        """Switch to the cue's camera: its key, pressed once per step through the group (the steps flash by quickly)."""
        presses = max(1, cue.presses)
        if cue.group == "driving":
            # Insert steps Hood, Nose, Chase, Cockpit and wraps (tested 2026-10-28), counted from the first after another
            # group was on (Home puts it there). Already in the group, it goes on from where it is.
            if self.driving_at is None:
                self.press("HOME", hold=0.03)
                time.sleep(0.05)
            else:
                presses = (cue.presses - self.driving_at) % DRIVING_CAMERAS
                if not presses:
                    return
            self.driving_at = cue.presses
        else:
            self.driving_at = None
        if cue.group == "cycle" and self.group_at not in ("external", "cycle"):
            self.press("PGDN", hold=0.03)             # End only steps through the external cameras once one is already on
            time.sleep(0.05)
        self.group_at = cue.group
        for n in range(presses):
            if n:
                time.sleep(0.05)                      # quick taps: the angles on the way flash by in a few frames
            self.press(cue.key, hold=0.03)

    def type_text(self, text: str) -> None:
        self.need_front()
        for ch in text:
            for f in (0x0004, 0x0004 | 0x0002):    # KEYEVENTF_UNICODE down, up
                inp = _INPUT(type=1, ki=_KB(0, ord(ch), f, 0, 0))
                user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
            time.sleep(0.03)

    def clear_text(self) -> None:
        """Empty the focused text box (Ctrl+A, Delete): the game keeps the last filter text, and typed text lands beside it."""
        self.need_front()
        for vk, flag in ((0x11, 0), (0x41, 0), (0x41, 2), (0x11, 2), (0x2E, 0), (0x2E, 2)):
            user32.keybd_event(vk, 0, flag, 0)
            time.sleep(0.05)
        time.sleep(0.4)

    def click_at(self, fx: float, fy: float) -> None:
        self.need_front()
        x, y, w, h = self.client_rect()
        user32.SetCursorPos(int(x + fx * w), int(y + fy * h))
        time.sleep(0.25)
        user32.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.08)
        user32.mouse_event(4, 0, 0, 0, 0)

    def quit(self) -> None:
        """Close the game. Leaving a replay with Esc and Enter can stick on its "Exit replay?" dialog, and a replay loops
        for ever, so a finished run just ends the process; the next run starts a fresh game anyway."""
        self._keep_graphics()
        if self.running():
            os.system(f'taskkill /IM {self.process} /F >nul 2>&1')
            time.sleep(3)
            self._restore_graphics()
        self.hwnd = None

    _gfx_keep: Optional[bytes] = None
    GFX_BACKUP = Path.home() / "StintRadioData" / "video_runs" / "graphics_options.user.xml"

    @staticmethod
    def _gfx_file() -> Optional[Path]:
        tail = Path("My Games") / "SimBin" / "RaceRoom Racing Experience" / "UserData" / "graphics_options.xml"
        for base in (Path.home() / "OneDrive" / "Documents", Path.home() / "Documents"):
            if (base / tail).exists():
                return base / tail
        return None

    def _keep_graphics(self) -> None:
        """Remember the user's display settings, the first time, before anything is changed. A copy is also kept on disk
        until the run puts them back: a run that was cut off left the game set for videos, and the next run restores the
        user's own copy from there."""
        f = self._gfx_file()
        if f is None or RaceRoomGame._gfx_keep is not None:
            return
        try:
            if self.GFX_BACKUP.exists():
                RaceRoomGame._gfx_keep = self.GFX_BACKUP.read_bytes()
            else:
                RaceRoomGame._gfx_keep = f.read_bytes()
                self.GFX_BACKUP.parent.mkdir(parents=True, exist_ok=True)
                self.GFX_BACKUP.write_bytes(RaceRoomGame._gfx_keep)
        except OSError:
            pass

    def _restore_graphics(self) -> None:
        """Put the user's own display settings back while the game is closed (a killed game can also write them back as
        1024x768, and the run itself sets full screen). The copy on disk goes once they are back."""
        f, keep = self._gfx_file(), RaceRoomGame._gfx_keep
        try:
            if f is not None and keep is not None:
                if f.read_bytes() != keep:
                    f.write_bytes(keep)
                self.GFX_BACKUP.unlink(missing_ok=True)
        except OSError:
            pass

    # The game's own Ultra preset, as its graphics menu writes it (read 2026-11-19): 8x MSAA, car shadows, Ultra motion
    # blur. The rest of Ultra is what the user already has, except visible cars (Ultra: 36, fewer than a full grid),
    # sharpening and exposure (Ultra: 0), which stay the user's.
    ULTRA = (("overallDetailLevel", 5), ("multiSampleLevel", 8), ("allowCarShadow", "true"), ("enableMotionBlur", "true"),
             ("allowedMotionBlurDetail", 3), ("motionBlurType", 1))

    @staticmethod
    def video_graphics(xml: bytes, mode: int, width: int, height: int) -> bytes:
        """The user's settings with the display set the way the runs need it: `mode` at the full screen size (the menu
        positions are measured on a full-screen game), at Ultra quality with motion blur. Everything else stays the
        user's, and the run puts the user's own file back afterwards."""
        text = xml.decode("utf-8", "replace")
        for tag, val in (("windowMode", mode), ("screenWidth", width), ("screenHeight", height)) + RaceRoomGame.ULTRA:
            text = re.sub(rf"(<{tag}\b[^>]*>)[^<]*(</{tag}>)", rf"\g<1>{val}\g<2>", text)
        return text.encode("utf-8")

    def _video_graphics(self) -> None:
        """Before the game starts for a run: full screen at the monitor's size. `quit` puts the user's settings back."""
        f, keep = self._gfx_file(), RaceRoomGame._gfx_keep
        if self.window_mode is None or f is None or keep is None:
            return
        try:
            w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
            if w >= 800 and h >= 600:
                if not self.GFX_BACKUP.exists():         # an earlier video's quit removed it: a run cut off from here on
                    self.GFX_BACKUP.parent.mkdir(parents=True, exist_ok=True)   # must still find the user's copy
                    self.GFX_BACKUP.write_bytes(keep)
                f.write_bytes(self.video_graphics(keep, self.window_mode, w, h))
        except OSError:
            pass

    def restart(self, settle: float = 50.0) -> None:
        """Quit the game and start it again from Steam, to the main menu. Exiting a replay and loading another one
        re-opens the first, so every replay gets a fresh game."""
        self.driving_at = None
        self._keep_graphics()
        if self.running():
            os.system(f'taskkill /IM {self.process} /F >nul 2>&1')
            time.sleep(6)
        self._video_graphics()                       # the user's copy is kept; full screen for the run (quit restores it)
        self.hwnd = None
        t_end = time.monotonic() + 240
        t_ask = 0.0
        asked = 0
        while True:
            if time.monotonic() >= t_ask:               # Steam sometimes lets one request go by: ask again every 50 s
                if asked % 2 == 0 or not _steam_exe():
                    os.startfile("steam://rungameid/211500")
                else:                                   # the other way in, in case the URL handler is stuck
                    subprocess.Popen([_steam_exe(), "-applaunch", "211500"])
                asked += 1
                t_ask = time.monotonic() + 50
            try:
                self.find_window()
                break
            except GameError:
                if time.monotonic() > t_end:
                    raise GameError("RaceRoom did not start")
                time.sleep(3)
        time.sleep(settle)                           # intro videos and news page

    # -- what is on screen
    def frame_sample(self, cols: int = 24, rows: int = 10) -> list[int]:
        """A grid of screen pixels over the game window, to tell a moving picture from a frozen one."""
        x, y, w, h = self.client_rect()
        dc = user32.GetDC(None)
        try:
            return [gdi32.GetPixel(dc, int(x + w * (i + 0.5) / cols), int(y + h * 0.75 * (j + 0.5) / rows))
                    for j in range(rows) for i in range(cols)]
        finally:
            user32.ReleaseDC(None, dc)

    def find_play(self) -> Optional[tuple]:
        """The first row's play arrow in the replay list, found on screen: (fraction across, fraction down) of the window, or None.
        The row has two small white icons (a star, then the play arrow) left of the file name; the arrow is the right one. Looking
        for it, instead of trusting a fixed place, survives the game's menu being moved by an update or drawn at another size."""
        x, y, w, h = self.client_rect()
        step = max(2, int(w / 1100))
        x0, x1, y0, y1 = int(x + w * 0.165), int(x + w * 0.212), int(y + h * 0.175), int(y + h * 0.232)
        dc = user32.GetDC(None)
        try:
            lit = set()
            for yy in range(y0, y1, step):
                for xx in range(x0, x1, step):
                    c = gdi32.GetPixel(dc, xx, yy)
                    r, g, b = c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF
                    if min(r, g, b) > 185:
                        lit.add((xx, yy))
        finally:
            user32.ReleaseDC(None, dc)
        blobs: list[list] = []
        seen: set = set()
        for p in sorted(lit):                         # groups of lit pixels that touch (one step apart)
            if p in seen:
                continue
            todo, blob = [p], []
            seen.add(p)
            while todo:
                q = todo.pop()
                blob.append(q)
                for dx in (-step, 0, step):
                    for dy in (-step, 0, step):
                        n = (q[0] + dx, q[1] + dy)
                        if n in lit and n not in seen:
                            seen.add(n)
                            todo.append(n)
            if len(blob) >= 3:
                blobs.append(blob)
        if not blobs:
            return None
        centres = [(sum(a for a, _ in b) / len(b), sum(c for _, c in b) / len(b)) for b in blobs]
        cx, cy = max(centres, key=lambda c: c[0])      # the right-most icon of the row: the play arrow
        return (cx - x) / w, (cy - y) / h

    def bar_shown(self) -> bool:
        """True if the replay bar is on screen. H toggles it and the game does not always take the key, so look instead of
        counting presses: the bar's ESC key cap is a white box (edges at 0.8201 and 0.8366 across, 0.930 to 0.955 down,
        measured on a 3440x1440 picture) on the bar's dark strip."""
        x, y, w, h = self.client_rect()
        ys = [int(y + h * (0.933 + 0.002 * i)) for i in range(10)]
        dc = user32.GetDC(None)
        try:
            def lit(fx: float) -> float:              # best lit share of the columns around fx (the edge is a few pixels wide)
                best = 0.0
                for dx in range(-3, 4):
                    xx = int(x + w * fx) + dx
                    n = 0
                    for yy in ys:
                        c = gdi32.GetPixel(dc, xx, yy)
                        n += min(c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF) > 170
                    best = max(best, n / len(ys))
                return best
            return lit(0.8201) > 0.7 and lit(0.8366) > 0.7
        finally:
            user32.ReleaseDC(None, dc)

    def hide_bar(self) -> bool:
        """Press H until the replay bar is gone (it is only taken while the replay runs). True when it is gone."""
        for _ in range(5):
            if not self.bar_shown():
                return True
            self.press("H")
            time.sleep(1.2)
        return not self.bar_shown()

    def moving(self, gap: float = 1.0) -> bool:
        """True if the picture changes over `gap` seconds. A paused replay is pixel-identical; a running one never is
        (flags, clouds, engines). The replay bar sits below the sampled area."""
        a = self.frame_sample()
        time.sleep(gap)
        b = self.frame_sample()
        return sum(1 for p, q in zip(a, b) if p != q) >= 5

    def start_playing(self, timeout: float = 90.0) -> None:
        """Press Space until the replay is running. Space is ignored while the replay still loads (its tips screen can
        last well beyond the usual settle on a full grid), so keep trying; a press on a running replay would pause it,
        so test the picture before every press."""
        t_end = time.monotonic() + timeout
        # A replay that just finished loading is still fading in, which looks like motion: wait for a still, paused picture
        # (two quiet checks in a row) before judging, or a replay that never started would pass for a running one.
        quiet, t_wait = 0, time.monotonic() + 45
        while quiet < 2 and time.monotonic() < t_wait:
            quiet = 0 if self.moving() else quiet + 1
        first = True
        while time.monotonic() < t_end:
            if not (first and quiet >= 2) and self.moving():     # a picture that never went still is a replay playing
                return                                           # by itself; later rounds: an earlier press landed late
            first = False
            self.press("SPACE")
            time.sleep(2.5)
            if self.moving():
                return
            time.sleep(2.0)
        raise GameError("the replay did not start playing")

    # -- replay screens
    def load_replay(self, name: str, settle: float = 12.0) -> None:
        """From the main menu: open the replay list, filter it to `name` and play the first row. The replay opens paused."""
        self.need_front()
        self.press("ESC")                            # a news video can pop up over the start page and swallow every click
        time.sleep(1.5)
        self.click_at(*self.LOGO)                    # the game starts on the page last left open (settings, for one)
        time.sleep(2.5)
        self.click_at(*self.ICON_REPLAYS)
        time.sleep(2.5)
        self.click_at(*self.SEARCH)
        time.sleep(0.5)
        self.clear_text()
        self.type_text(name)
        time.sleep(1.5)
        play = self.find_play()
        if play is None:
            print("the play arrow was not found on screen; using its usual place", flush=True)
        self.click_at(*(play or self.FIRST_PLAY))
        time.sleep(settle)

    def exit_replay(self, settle: float = 10.0) -> None:
        """Esc asks "Exit replay?" with Exit highlighted; Enter confirms. Load the next replay only after the settle."""
        self.press("ESC")
        time.sleep(1.5)
        self.press("ENTER")
        time.sleep(settle)


# ---- recording ------------------------------------------------------------------------------------------------------
class Cancelled(RuntimeError):
    pass


@dataclass
class Recording:
    raw: str
    offset: float                     # seconds of the raw file before the replay started playing
    duration: float                   # seconds of replay recorded
    plan: list[Cue]
    marks: list = field(default_factory=list)   # (seconds into the raw file, the driver's race progress): lines two passes up
    log: list = field(default_factory=list)     # (seconds into the raw file, TelemetryFrame) once a second: the commentary's facts


def record(info: ReplayInfo, game: RaceRoomGame, obs, cfg: RaceRoomSettings, load: bool = True,
           progress: Callable[[float, str], None] = lambda f, m: None,
           cancelled: Callable[[], bool] = lambda: False, seed: int = 1, out_dir: str | None = None,
           telemetry=None, live=None, weights: dict | None = None, angles: dict | None = None) -> Recording:
    """Play the replay in real time while OBS records it and the camera groups cycle. `obs` is driverdirector.obs.Obs.
    The game must be at its main menu (or `load=False` and the replay already open and paused at the start).
    A replay loops instead of stopping, so with `telemetry` (raceroom_telemetry.R3EMemory) the recording also ends the
    moment the replay wraps back to its start, and the loop is cut off. With `live` (raceroom_overlay.LiveOverlay) the same
    readings feed the leaderboard overlay that OBS shows on top of the picture."""
    from . import raceroom_telemetry as tel
    t0 = max(0.0, cfg.t_start)
    end = min(info.duration, cfg.t_end) if cfg.t_end else info.duration
    length = end - t0
    if length < 10:
        raise ValueError("nothing to record: the range is shorter than 10 seconds")
    if telemetry is not None and not cfg.t_end:    # the header's length ends on the last lap: play on to the finish
        length += cfg.overrun_s
    if load:
        progress(0.0, f"loading {info.name}")
        game.load_replay(info.name)
        if telemetry is not None:                  # the game must really be in the replay: a missed click leaves it on the list
            for attempt in (1, 2):
                if _wait_for(lambda: bool(telemetry.read().track), 40.0):
                    break
                if attempt == 1:
                    progress(0.0, "the replay did not open; clicking its play button again")
                    game.need_front()
                    game.click_at(*(game.find_play() or game.FIRST_PLAY))
                    time.sleep(12.0)
            else:
                raise GameError("the replay did not open (the game is still on its replay list)")
    game.need_front()
    if t0 >= 6:
        _skip(game, t0)                            # the replay is paused, so the skips land exactly
    plan = camera_plan(length, cfg, seed, weights, angles)
    marks: list = []
    log: list = []
    obs.set_scene(cfg.scene)
    time.sleep(1.0)
    obs.start_record(out_dir)
    rec_t = time.monotonic()
    try:                                       # the file began before the check that saw its first bytes (up to seconds):
        rec_t -= max(0.0, float(obs.record_elapsed()))   # OBS's own count puts time 0 where the file's is
    except Exception:
        pass
    try:
        time.sleep(1.5)
        game.camera(plan[0])
        game.start_playing()
        if cfg.hide_ui:                            # H is only taken once the replay runs; the moment with the bar is cut off
            time.sleep(1.5)
            if hasattr(game, "hide_bar"):
                if not game.hide_bar():
                    progress(0.0, "the replay bar would not hide")
            else:
                game.press("H")
            time.sleep(1.0)
        game.camera(plan[0])                        # the first press can be lost while the replay loads: say it again once it runs
        t_play = time.monotonic()
        offset = t_play - rec_t
        state = {"frame": telemetry.read() if telemetry else None, "wrap": None, "obs_at": time.monotonic(),
                 "logged": 0.0, "finished": None}

        def wrapped() -> bool:
            if time.monotonic() - state["obs_at"] > 10.0:          # OBS died or stopped (full disk, crash): do not play on for nothing
                state["obs_at"] = time.monotonic()
                st = obs.status() if hasattr(obs, "status") else {}
                if not st.get("dry_run") and not st.get("recording"):
                    raise RecordingLost("OBS stopped recording part-way (it crashed, or the disk is full)")
            if not telemetry:
                return False
            frame = telemetry.read()
            if tel.wrapped(state["frame"], frame):
                state["wrap"] = time.monotonic()
                return True
            state["frame"] = frame
            now = time.monotonic()
            if now - state["logged"] >= 1.0:
                state["logged"] = now
                log.append((now - rec_t, frame))
            me = frame.by_name(cfg.driver) if cfg.driver else None
            if me is not None and me.finish_status >= 1 and me.laps >= 1 and state["finished"] is None:
                state["finished"] = now                # crossed the line (or out): a little more, then stop
                progress(min(0.99, (now - t_play) / length), "the driver has finished")
            if state["finished"] is not None and now - state["finished"] >= cfg.after_finish_s and not cfg.t_end:
                state["wrap"] = now
                return True
            p = _focus_progress(frame, cfg.driver)
            if p is not None:
                marks.append((time.monotonic() - rec_t, p))
            if live:
                live.update(frame, time.monotonic())
            return False

        for i, cue in enumerate(plan):
            if i:
                if _wait_until(t_play + cue.t, cancelled, wrapped):
                    break
                game.camera(cue)
            progress(min(0.99, (time.monotonic() - t_play) / length), f"{cue.group} camera")
        else:
            _wait_until(t_play + length, cancelled, wrapped)
        game.press("SPACE")                         # pause
        if state["wrap"]:                           # the replay ran out first: keep what was real, drop the restart
            length = max(10.0, min(length, state["wrap"] - t_play - 1.0))
    finally:
        try:
            raw = obs.stop_record()
        except Exception:
            raw = ""
        if cfg.hide_ui:
            try:
                if not (hasattr(game, "bar_shown") and game.bar_shown()):
                    game.press("H")                 # bring the bar back for whoever uses the game next
            except GameError:
                pass
    if not raw and hasattr(obs, "status") and not obs.status().get("dry_run"):
        raise RecordingLost("OBS did not keep the recording (it was not recording when the replay ended)")
    progress(1.0, "recorded")
    return Recording(raw, offset, length, plan, marks, log)


def _wait_for(check, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if check():
                return True
        except Exception:
            pass
        time.sleep(1.0)
    return False


def _focus_progress(frame, driver: str) -> Optional[float]:
    """How far the driver is into the race (laps and distance, in the overlay's units), or None if not in the telemetry."""
    from .raceroom_overlay import progress, track_length
    last = driver.split()[-1].lower() if driver.split() else ""
    d = next((d for d in frame.drivers if last and d.name.lower().endswith(last)), None)
    return progress(d.laps, d.lap_distance, track_length(frame)) if d else None


def align(main: Recording, inset: Recording, anchor: float = 30.0) -> tuple[float, float, float]:
    """Where to cut two recordings of the same replay so they show the same moment: (start in the main raw file, start in the
    inset raw file, seconds to use). Each pass starts playing a second or two off the other, so the driver's progress marks
    tell how far. Every moment the car is moving is matched (the grid and pit stops, where progress stands still, cannot be
    placed) and the median shift is used: one moment alone can fall on the standing grid and miss by minutes."""
    start1, start2 = main.offset, inset.offset
    dur = min(main.duration, inset.duration)
    end1, end2 = main.offset + main.duration, inset.offset + inset.duration
    m1 = [m for m in main.marks if m[0] <= end1]
    m2 = [m for m in inset.marks if m[0] <= end2]
    if len(m1) < 10 or len(m2) < 10:
        return start1, start2, dur
    ps = [p for _, p in m2]
    if any(b < a - 0.5 for a, b in zip(ps, ps[1:])):
        return start1, start2, dur                 # not usable (a restart in the middle)
    ts = [t for t, _ in m2]
    lo = max(m1[0][1], ps[0]) + 0.05               # past where both passes stood still at the start
    hi = min(m1[-1][1], ps[-1])
    shifts = []
    for (ta, pa), (tb, pb) in zip(m1, m1[1:]):
        if not lo < pa < hi or pb - pa <= 1e-4 * (tb - ta + 1e-9):
            continue                               # standing still here: no single moment matches
        k = bisect.bisect_left(ps, pa)
        if not 0 < k < len(ps):
            continue
        r0, r1 = ps[k - 1], ps[k]
        if r1 - r0 <= 1e-6:
            continue
        u = ts[k - 1] + (ts[k] - ts[k - 1]) * (pa - r0) / (r1 - r0)
        shifts.append(u - ta)
    if len(shifts) < 5:
        return start1, start2, dur
    shifts.sort()
    d = shifts[len(shifts) // 2]                   # inset raw time = main raw time + d, for the same replay moment
    ideal = start1 + d
    shift = max(0.0, start2 - ideal)               # the inset has nothing before it played: start the main picture later
    inset_start, main_start = ideal + shift, start1 + shift
    return main_start, inset_start, max(10.0, min(end1 - main_start, end2 - inset_start))


def _skip(game: RaceRoomGame, seconds: float) -> None:
    """Skip forward `seconds` in a paused replay with Shift+Right (6 s each)."""
    n = int(seconds // 6)
    game.need_front()
    for _ in range(n):
        for name, down in (("SHIFT", True), ("RIGHT", True), ("RIGHT", False), ("SHIFT", False)):
            code = SCAN[name]
            ext = isinstance(code, tuple)
            code = code[0] if ext else code
            flags = 0x0008 | (0x0001 if ext else 0) | (0 if down else 0x0002)
            inp = _INPUT(type=1, ki=_KB(0, code, flags, 0, 0))
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
            time.sleep(0.08)
        time.sleep(0.15)


def _steam_exe() -> str:
    """steam.exe, from the registry, or '' when it cannot be found."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            exe = winreg.QueryValueEx(k, "SteamExe")[0]
        return exe if os.path.isfile(exe) else ""
    except (OSError, ImportError):
        return ""


def _wait_until(t: float, cancelled: Callable[[], bool], stop: Callable[[], bool] = lambda: False) -> bool:
    """Wait for the monotonic time `t`; True if `stop()` ended the wait early."""
    while True:
        left = t - time.monotonic()
        if cancelled():
            raise Cancelled("cancelled")
        if left <= 0:
            return False
        if stop():
            return True
        time.sleep(min(0.25, left))


# ---- finishing and publishing ---------------------------------------------------------------------------------------
def slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")


def title_lines(info: ReplayInfo, driver: str = "") -> list[str]:
    who = driver or info.driver or "Driver"
    place = f" - P{info.finish}" if info.finish > 0 and info.session.lower() == "race" else ""
    return [who, f"{info.track} {info.layout}".strip(), f"{info.session}{place} - {info.car}".strip(" -")]


def final_name(info: ReplayInfo, driver: str = "") -> str:
    return f"{slug(info.track)}_{info.date or 'replay'}_{slug(info.session or 'session')}_{slug(driver or info.driver or 'driver')}.mp4"


def finish(info: ReplayInfo, rec: Recording, cfg: RaceRoomSettings, out_dir: str, driver: str = "",
           progress: Callable[[float, str], None] | None = None, inset: Recording | None = None) -> str:
    """Trim to the replay, add the opening title and the fades: the finished video. With `inset` (a second pass over the
    same replay, other cameras) it is shown in a box in the top right corner, cut to the same moment as the main picture."""
    main_start, inset_start, dur = (rec.offset, 0.0, rec.duration) if inset is None else align(rec, inset)
    from . import compose
    driver = driver or cfg.driver
    out = str(Path(out_dir) / final_name(info, driver))
    n = 2
    while Path(out).exists():
        out = str(Path(out_dir) / final_name(info, driver).replace(".mp4", f" ({n}).mp4"))
        n += 1
    extra = {} if inset is None else {"inset": inset.raw, "inset_offset": inset_start, "inset_size": cfg.inset_size, "inset_audio": "driving" in (cfg.inset_weights or {}) and "driving" not in (cfg.main_weights or {})}
    compose.compose_cinematic(rec.raw, out, main_start, dur, None, progress=progress, letterbox=0.0,
                              grade="none", fade_s=cfg.fade_s, title=title_lines(info, driver) if cfg.title_s else (),
                              title_s=cfg.title_s, game_level_db=0.0, **extra)
    return out


def earlier_races(info: ReplayInfo, cfg: RaceRoomSettings, replays: list[ReplayInfo] | None = None) -> list[tuple]:
    """The driver's races in the same week before this one, oldest first: (track, car, place, field, race day). From the
    replays' headers (their finishing place and number of cars)."""
    day, week, _ = race_day(info, cfg)
    if not week:
        return []
    out = []
    for r in sorted(replays if replays is not None else list_replays(include_best=False), key=lambda r: r.timestamp):
        if r.timestamp >= info.timestamp or r.session.lower() != "race" or r.finish <= 0:
            continue
        d, wk, _ = race_day(r, cfg)
        if wk == week:
            out.append((r.track, r.car, r.finish, r.players, d))
    return out


def race_day(info: ReplayInfo, cfg: RaceRoomSettings) -> tuple[int, int, str]:
    """(race day 1 to 7, week number, "Monday 16 November 2026") of a replay, counted from the settings' `week_start`
    (the day the weekly tracks changed). (0, 0, "") when the replay has no date."""
    from datetime import date
    try:
        day = date.fromisoformat(info.date or info.name[:10])
        n = (day - date.fromisoformat(cfg.week_start)).days
    except ValueError:
        return 0, 0, ""
    return n % 7 + 1, n // 7 + 1, f"{day:%A} {day.day} {day:%B %Y}"


def draft(info: ReplayInfo, cfg: RaceRoomSettings, yt, report: SessionReport | None = None, driver: str = "",
          length: float = 0.0, voice: bool = False) -> dict:
    """YouTube title, description and tags for the finished video (`yt` is the YouTubeSettings). `voice`: it has the
    AI commentary (said in the description)."""
    from . import youtube
    who = driver or cfg.driver or info.driver or "Driver"
    session = info.session or "session"
    facts = []
    day, week, when = race_day(info, cfg)
    if day:
        facts.append(f"Race day {day} of this week's tracks, {when}.")
    if info.finish > 0 and session.lower() == "race":
        facts.append(f"Finished P{info.finish}" + (f" of {info.players}" if info.players > 1 else "") + ".")
    me = report.driver(who) if report else None
    if me and me.get("bestLapTimeMs", -1) > 0:
        facts.append(f"Best lap {lap_text(me['bestLapTimeMs'])}.")
    if report:
        w = report.weather
        bits = [x for x in (w.get("time_of_day", ""), str(w.get("mood", "")).replace("_", " "),
                            f"{w['ambientTempC']} C air" if "ambientTempC" in w else "") if x]
        if bits:
            facts.append("Conditions: " + ", ".join(bits) + ".")
    facts.append(f"Car: {info.car}.")
    d = youtube.draft_metadata(yt, who, info.track, session, [], length, " ".join(facts), music=False, voice=voice,
                               game="RaceRoom Racing Experience")
    title = cfg.title_template.format(driver=who, track=info.track, session=session, day=day, week=week, date=when)
    if len(title) > 100:                              # YouTube's limit: the game's name gives way first
        title = title.replace("RaceRoom Racing Experience", "RaceRoom")
    d["title"] = title[:100]
    d["tags"] = list(cfg.tags)
    return d


# ---- OBS scene ------------------------------------------------------------------------------------------------------
WINDOW_ID = "RaceRoom Racing Experience:One:RRRE64.exe"      # OBS game-capture window id: title:class:exe


def kerbapex_layout(base_w: float, base_h: float, size: float, corner: str, margin: float = 0.02) -> dict:
    """Where the KerbApex overlay goes: its box (the overlay is drawn 32:21) and the OBS alignment of the chosen corner."""
    w = base_w * size
    h = w * 21 / 32
    top, left = corner.startswith("top"), corner.endswith("left")
    m = base_w * margin
    return {"w": int(w), "h": int(h), "x": m if left else base_w - m, "y": m if top else base_h - m,
            "alignment": (1 if left else 2) | (4 if top else 8)}       # OBS: left 1, right 2, top 4, bottom 8


def ensure_kerbapex(obs, cfg: RaceRoomSettings, url: str) -> None:
    """The KerbApex overlay as a browser source of the scene, in the chosen corner, on top. `url` is its page."""
    c = obs._req()
    v = c.get_video_settings()
    g = kerbapex_layout(v.base_width, v.base_height, cfg.kerbapex_size, cfg.kerbapex_corner)
    settings = {"url": url, "width": g["w"], "height": g["h"], "fps": 30, "reroute_audio": False, "shutdown": False,
                "restart_when_active": False}
    inputs = [i["inputName"] for i in c.get_input_list().inputs]
    items = [i["sourceName"] for i in c.get_scene_item_list(cfg.scene).scene_items]
    if cfg.kerbapex_source not in inputs:
        c.create_input(cfg.scene, cfg.kerbapex_source, "browser_source", settings, True)
    else:
        c.set_input_settings(cfg.kerbapex_source, settings, True)
        if cfg.kerbapex_source not in items:
            c.create_scene_item(cfg.scene, cfg.kerbapex_source, True)
    item = c.get_scene_item_id(cfg.scene, cfg.kerbapex_source).scene_item_id
    c.set_scene_item_transform(cfg.scene, item, {"positionX": g["x"], "positionY": g["y"], "alignment": g["alignment"],
                                                 "boundsType": "OBS_BOUNDS_NONE"})
    c.set_scene_item_enabled(cfg.scene, item, True)
    c.set_scene_item_index(cfg.scene, item, 98)


def ensure_scene(obs, cfg: RaceRoomSettings, overlay_url: str = "") -> list[str]:
    """Create the RaceRoom scene in OBS if it is missing: a game capture of the RaceRoom window scaled to the canvas, plus
    the shared game-audio source when there is one, plus the overlay browser source when `overlay_url` is given. Existing
    scenes and sources are left alone (the overlay's address is refreshed). Returns what was added."""
    c = obs._req()
    added = []
    if cfg.scene not in [s["sceneName"] for s in c.get_scene_list().scenes]:
        c.create_scene(cfg.scene)
        added.append(f"scene {cfg.scene}")
    inputs = [i["inputName"] for i in c.get_input_list().inputs]
    items = [i["sourceName"] for i in c.get_scene_item_list(cfg.scene).scene_items]
    if cfg.capture_source not in inputs:
        c.create_input(cfg.scene, cfg.capture_source, "game_capture",
                       {"capture_mode": "window", "window": WINDOW_ID, "priority": 2, "capture_cursor": False}, True)
        added.append(f"source {cfg.capture_source}")
    elif cfg.capture_source not in items:
        c.create_scene_item(cfg.scene, cfg.capture_source, True)
    if cfg.audio_source in inputs and cfg.audio_source not in items:
        c.create_scene_item(cfg.scene, cfg.audio_source, True)
        added.append(f"audio {cfg.audio_source}")
    v = c.get_video_settings()
    item = c.get_scene_item_id(cfg.scene, cfg.capture_source).scene_item_id
    c.set_scene_item_transform(cfg.scene, item, {
        "boundsType": "OBS_BOUNDS_SCALE_INNER", "boundsAlignment": 0, "boundsWidth": float(v.base_width),
        "boundsHeight": float(v.base_height), "positionX": v.base_width / 2, "positionY": v.base_height / 2,
        "alignment": 0})
    if overlay_url:
        settings = {"url": overlay_url, "width": int(v.base_width), "height": int(v.base_height), "fps": 30,
                    "reroute_audio": False, "shutdown": False, "restart_when_active": False}
        if cfg.overlay_source not in inputs:
            c.create_input(cfg.scene, cfg.overlay_source, "browser_source", settings, True)
            added.append(f"source {cfg.overlay_source}")
        else:
            c.set_input_settings(cfg.overlay_source, settings, True)
            if cfg.overlay_source not in items:
                c.create_scene_item(cfg.scene, cfg.overlay_source, True)
        top = c.get_scene_item_id(cfg.scene, cfg.overlay_source).scene_item_id
        c.set_scene_item_enabled(cfg.scene, top, True)
        c.set_scene_item_index(cfg.scene, top, 99)                    # on top of the game picture
    return added


# ---- disk space, raw files and joined videos ------------------------------------------------------------------------
GB = 2 ** 30
GB_PER_MINUTE = 0.9                    # measured 2026-11: OBS raw files and finished videos at 3440x1440, both about this


def space_needed(seconds: float, passes: int = 2) -> int:
    """Bytes a video needs while it is made: one raw file per pass plus the finished video, and a margin."""
    return int(((passes + 1) * GB_PER_MINUTE * seconds / 60 + 5) * GB)


def is_raw(p: Path) -> bool:
    """An OBS raw recording (named by OBS's own pattern), not a finished video (`<track>_<date>_<session>_<driver>`)."""
    return re.search(r"_\d{4}-\d{2}-\d{2}_", p.name) is None


def finished_videos(out_dir: str) -> list[Path]:
    """The finished videos of the folder, oldest first."""
    return sorted((p for p in Path(out_dir).glob("*.mp4") if not is_raw(p)), key=lambda p: p.stat().st_mtime)


def check_space(out_dir: str, seconds: float, passes: int = 2, make_room: bool = False, keep: tuple = (),
                free: Callable[[str], int] | None = None, say: Callable[[str], None] = lambda m: None) -> int:
    """Raise SpaceError unless the video drive has room for this video. With `make_room` the oldest finished videos
    (never those in `keep`) are deleted until it fits. Returns the free bytes."""
    import shutil
    free = free or (lambda d: shutil.disk_usage(d).free)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    need = space_needed(seconds, passes)
    if make_room:
        for old in finished_videos(out_dir):
            if free(out_dir) >= need:
                break
            if str(old) in keep:
                continue
            say(f"low space: deleting the oldest finished video {old.name}")
            old.unlink()
    have = free(out_dir)
    if have < need:
        raise SpaceError(f"the video drive is too full: {out_dir} has {have / GB:.0f} GB free and this video needs about "
                         f"{need / GB:.0f} GB. Free some space (raw recordings and old videos) and try again.")
    return have


def remove_raw(*recs) -> list[str]:
    """Delete the raw recordings of a video (only finished videos are kept). Returns what was deleted."""
    gone = []
    for r in recs:
        raw = getattr(r, "raw", r) if r else ""
        if raw and Path(raw).is_file():
            try:
                Path(raw).unlink()
                gone.append(raw)
            except OSError as e:                    # still held (OBS closing it): never hide the error that ended the run
                print(f"could not remove raw {raw}: {e}", flush=True)
    return gone


def join_chapters(parts: list[tuple[str, float, int]]) -> list[tuple[float, str]]:
    """Chapters of a video joined from several races. `parts` are (track, seconds, finishing place) in order: each race
    gets its start, its halfway point and its closing laps."""
    out, at = [], 0.0
    for track, n, place in parts:
        out += [(at, f"{track}: race start" + (f" (finished P{place})" if place else "")),
                (at + n / 2, f"{track}: halfway"), (at + max(n - 150, n * 0.8), f"{track}: closing laps")]
        at += n
    return out


def join_draft(drafts: list[dict], lengths: list[float], places: list[int]) -> dict:
    """Title, description (with chapters) and tags of the joined video, from each race's own draft."""
    from . import youtube
    split = [d["title"].split("|") if "|" in d["title"] else ["", d["title"], ""] for d in drafts]
    tracks = [s[1].strip().removesuffix(" Race") for s in split]
    who, game = split[0][0].strip(), split[0][-1].strip()
    paras = [d["description"].split("\n\n") for d in drafts]
    footer = [x for x in paras[-1][1:] if not x.startswith("Chapters")]
    ch = join_chapters(list(zip(tracks, lengths, places)))
    lines = [p[0] for p in paras] + ["", "Chapters"] + [f"{youtube.clock(t)} {l}" for t, l in ch]
    desc = "\n".join(lines) + ("\n\n" + "\n\n".join(footer) if footer else "")
    return {"title": " | ".join(x for x in (who, " + ".join(tracks), game) if x)[:100], "description": desc[:4900],
            "tags": drafts[0].get("tags", [])}


def join_videos(videos: list[str], out: str, run=None) -> str:
    """Put finished videos end to end without re-encoding (they come from the same pipeline, so the streams match)."""
    import subprocess
    lst = Path(out).with_suffix(".txt")
    lst.write_text("".join("file '" + v.replace("\\", "/").replace("'", "'\\''") + "'\n" for v in videos), encoding="utf-8")
    try:
        r = (run or subprocess.run)(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                                     "-c", "copy", out])
        if getattr(r, "returncode", 0):
            raise RuntimeError("ffmpeg could not join the videos")
    finally:
        lst.unlink(missing_ok=True)
    return out
