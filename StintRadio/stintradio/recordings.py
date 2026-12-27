"""What happens to a live recording afterwards: it is moved to another drive, and it can be uploaded to YouTube.

    python -m stintradio record move           every finished recording goes to `recording.move_to`
    python -m stintradio record draft FILE     the title and description an upload would get
    python -m stintradio record upload FILE    upload it as a private draft
    python -m stintradio record youtube        which channel is connected
    python -m stintradio record connect [CLIENT_FILE]   sign in to YouTube in the browser

Moving runs on its own, at the lowest priority for the processor and the disks, and waits while you drive or record. The original is
removed only after the copy was read back and is the same. A drive that drops out costs nothing: the recording stays where it is and is
tried again, now and after the next recording."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import livecapture as LC
from . import livecapture_setup as RS
from . import mp4tracks
from .config import RecordingSettings

NAME = re.compile(r"^(?P<game>.+)_(?P<at>\d{4}\.\d\d\.\d\d-\d\d\.\d\d)(?: \(\d+\))?\.mp4$")   # only what the recorder made
MUTEX = "KerbApexRecordingMover"
CHUNK = 4 << 20
TRIES, AGAIN_S = 10, 30.0
SPARE = 5 * LC.GB                                      # stays free on the drive it goes to


def move_file() -> Path:
    return RS.home() / "move.json"


def read_move(now: Optional[float] = None) -> str:
    """What the mover says, or "" when it has nothing (more) to say."""
    try:
        d = json.loads(move_file().read_text(encoding="utf-8"))
        return d["message"] if not d["busy"] or (now or time.time()) - d["at"] < 30 else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def last_file() -> str:
    """The last recording that was moved, where it is now."""
    try:
        return str(json.loads(move_file().read_text(encoding="utf-8")).get("to") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def say(message: str, busy: bool = True, to: str = "") -> None:
    try:
        RS.home().mkdir(parents=True, exist_ok=True)
        tmp = move_file().with_suffix(".tmp")
        tmp.write_text(json.dumps({"message": message, "busy": busy, "at": time.time(), "to": to or last_file()}), encoding="utf-8")
        tmp.replace(move_file())
    except OSError:
        pass


# ---- which files -----------------------------------------------------------------------------------------------------

def recordings(where: str) -> list:
    """The recorder's own files in a folder, oldest first; other videos there are never touched."""
    try:
        return sorted((f for f in Path(where).iterdir() if NAME.match(f.name) and f.is_file()), key=lambda f: f.stat().st_mtime)
    except OSError:
        return []


def sources(cfg: RecordingSettings) -> list:
    """The folders recordings can be in before they are moved: yours, and the one used when its drive did not answer."""
    to = os.path.normcase(os.path.abspath(cfg.move_to))
    return [d for d in dict.fromkeys((LC.folder(cfg), LC.folder(RecordingSettings()))) if os.path.normcase(os.path.abspath(d)) != to]


def last_moved() -> str:
    """The folder of the last recording that was moved."""
    return str(Path(last_file()).parent) if last_file() else ""


def newest(cfg: RecordingSettings) -> Optional[Path]:
    """The last recording, wherever it is by now: also where the mover put it, when that folder is not set any more."""
    found = [f for d in dict.fromkeys((*sources(cfg), cfg.move_to, last_moved())) if d for f in recordings(d)]
    return max(found, key=lambda f: f.stat().st_mtime, default=None)


# ---- moving ----------------------------------------------------------------------------------------------------------

class Full(Exception):
    pass


class InUse(Exception):
    """Copied, but the original cannot be removed yet: it is open somewhere (a player, an upload)."""


def remove(src: Path) -> None:
    try:
        src.unlink()
    except PermissionError:
        raise InUse from None


def digest(path: Path, wait: Callable[[], None]) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(CHUNK):
            h.update(block)
            wait()
    return h.hexdigest()


def move(src: Path, folder: str, wait: Callable[[], None] = lambda: None, free: Callable[[str], int] = lambda d: shutil.disk_usage(d).free) -> Path:
    """Copy, read the copy back, compare, and only then remove the original. Returns the new place. `wait` is called all the time: it
    holds the copying while you drive."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    size, to = src.stat().st_size, Path(folder) / src.name
    n = 1
    while to.exists() and to.stat().st_size != size:       # another recording of the same minute
        n += 1
        to = Path(folder) / f"{src.stem} ({n}){src.suffix}"
    if to.exists() and digest(to, wait) == digest(src, wait):  # copied before, but the original could not be removed then
        remove(src)
        return to
    if free(folder) < size + SPARE:
        raise Full
    part = to.with_name(to.name + ".part")
    h = hashlib.sha256()
    try:
        with open(src, "rb") as a, open(part, "wb") as b:
            while block := a.read(CHUNK):
                b.write(block)
                h.update(block)
                wait()
            b.flush()
            os.fsync(b.fileno())
        if digest(part, wait) != h.hexdigest():
            raise OSError("the copy is not the same as the original")
        shutil.copystat(src, part)
        part.replace(to)
    except BaseException:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    remove(src)
    return to


def background() -> None:
    """The lowest priority Windows has, for the disks too."""
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x00100000)          # PROCESS_MODE_BACKGROUND_BEGIN


def move_all(cfg: RecordingSettings, busy: Callable[[], bool], sleep: Callable[[float], None] = time.sleep, now: Callable[[], float] = time.monotonic,
             mover: Callable = move) -> int:
    """Move every finished recording. `busy`: you are driving or recording. Returns how many could not be moved."""
    seen, tries = [-1e9], 0

    def wait() -> None:
        if now() - seen[0] < 1.0:
            return
        while busy():
            say("Moving the recording waits until you have finished driving.")
            sleep(2.0)
        seen[0] = now()
        say(f"Moving the recording to {cfg.move_to}…")

    skip: set = set()
    while todo := [f for d in sources(cfg) for f in recordings(d) if f not in skip]:
        try:
            seen[0] = -1e9
            wait()
            to = mover(todo[0], cfg.move_to, wait)
            tries = 0
            say(f"Moved to {to}.", busy=False, to=str(to))
        except InUse:
            skip.add(todo[0])
            say(f"{todo[0].name} is in use: it was copied to {cfg.move_to}, and the original goes after the next recording.", busy=False)
        except Full:
            say(f"{cfg.move_to} has no room for {todo[0].name}: it stays in {todo[0].parent}.", busy=False)
            return len(todo)
        except OSError:
            tries += 1
            if tries >= TRIES:
                say(f"{cfg.move_to} could not be written to: {todo[0].name} stays in {todo[0].parent} and is tried again after the next recording.", busy=False)
                return len(todo)
            say(f"{cfg.move_to} does not answer; trying again…")
            sleep(AGAIN_S)
    return len(skip)


# ---- YouTube ---------------------------------------------------------------------------------------------------------

def replay_of(video: Path, length: float, replays: list):
    """The game's own replay of the recorded race: it knows the track, the car and the result. One that began while this was recorded;
    a race before a practice, the last one first."""
    m = NAME.match(video.name)
    if not m:
        return None
    began = datetime.strptime(m["at"], "%Y.%m.%d-%H.%M").timestamp()
    hits = [r for r in replays if began - 300 <= r.timestamp <= began + length + 60]
    return max(hits, key=lambda r: (r.session.lower() == "race", r.timestamp), default=None)


def live_text(text: str) -> str:
    """The replay videos' description, saying what a live recording is."""
    return text.replace("directed automatically from the replay in", "recorded live in").replace("Made with DriverDirector.\n\n", "")


def draft(video: str) -> dict:
    """Title, description and tags, from the race's replay when there is one."""
    import subprocess
    from driverdirector import raceroom as rr
    from driverdirector.config import Settings as DirectorSettings
    s = DirectorSettings.load()
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video], capture_output=True, text=True,
                         creationflags=LC.NO_WINDOW)
    length = float(out.stdout.strip() or 0)
    m = NAME.match(Path(video).name)
    info = replay_of(Path(video), length, rr.list_replays(include_best=False)) if m and m["game"].startswith("RaceRoom") else None
    if info:
        d = rr.draft(info, s.raceroom, s.youtube, rr.find_report(info), length=length)
        return {"title": d["title"], "description": live_text(d["description"]), "tags": [t for t in d["tags"] if t.lower() != "replay"], "replay": info.name}
    game, at = (m["game"], m["at"][:10].replace(".", "-")) if m else (Path(video).stem, "")
    return {"title": f"{game} {at}".strip()[:100], "description": "Recorded live with KerbApex.", "tags": [], "replay": ""}


def upload(video: str, out: Callable[[str], None]) -> int:
    """Upload as a private draft; making it public is done on YouTube, by the person."""
    from driverdirector import youtube
    from driverdirector.config import Settings as DirectorSettings
    s, d, shown = DirectorSettings.load(), draft(video), [0.0]
    try:
        mp4tracks.show(video, every=False)                             # so that YouTube cannot take the wrong sound
    except (OSError, ValueError):
        out("The separate sound tracks could not be hidden; check the sound on YouTube.")

    def progress(done: int, total: int) -> None:
        if time.time() - shown[0] > 10:
            shown[0] = time.time()
            out(f"uploaded {done / max(total, 1):.0%}")
    try:
        res = youtube.upload(s.youtube, video, d["title"], d["description"], privacy="private", tags=d["tags"], progress=progress)
    except youtube.YouTubeError as e:
        out(f"The upload failed: {e}")
        return 1
    out(f"Uploaded as a private draft: {d['title']}  {res['url']}")
    return 0


def youtube_state() -> dict:
    """{"channel": the connected one or "", "client": the Google client file is there, "next": what to do}. The sign-in is DriverDirector's."""
    from driverdirector import youtube
    from driverdirector.config import Settings as DirectorSettings
    st = youtube.status(DirectorSettings.load().youtube)
    return {"channel": st["channel"] or "", "client": st["configured"], "next": st["next_step"]}


def connect(client_file: str, out: Callable[[str], None]) -> int:
    """Sign in on Google's own page in the browser. A client file that is given is kept in the settings once it proves to be one."""
    from driverdirector import youtube
    from driverdirector.config import Settings as DirectorSettings
    s = DirectorSettings.load()
    try:
        if client_file:
            s.youtube.client_secret_path = client_file
            youtube.load_client(s.youtube)
            s.save()
        r = youtube.authorize(s.youtube, announce=lambda url: out("Sign in to Google in the browser window that opened, within 5 minutes."))
    except youtube.YouTubeError as e:
        out(f"Not connected: {e}")
        return 1
    out(f"Connected to YouTube: {r.get('channel') or 'the channel name could not be read'}")
    return 0


def main(argv: list, cfg: RecordingSettings, out: Callable[[str], None]) -> int:
    if argv[0] == "move":
        if not cfg.move_to:
            return 0
        from .single import acquire
        if not acquire(MUTEX, wait=2.0):
            return 0                                                   # one is at work; it looks for new recordings itself
        background()
        game = LC.Game()
        return 1 if move_all(cfg, lambda: LC.read_status()["state"] in ("recording", "stopping") or game.look()["driving"]) else 0
    if argv[0] == "youtube":
        out(json.dumps(youtube_state()))
        return 0
    if argv[0] == "connect":
        return connect(argv[1] if len(argv) > 1 else "", out)
    if argv[0] == "tracks":
        if len(argv) < 3 or argv[1] not in ("show", "hide"):
            out("record tracks show|hide FILE")
            return 2
        try:
            mp4tracks.show(argv[2], every=argv[1] == "show")
            out(f"Sound tracks a player can see: {mp4tracks.visible(argv[2])}")
        except (OSError, ValueError) as e:
            out(f"The file could not be changed: {e}")
            return 1
        return 0
    if len(argv) < 2:
        out("Which file?")
        return 2
    if argv[0] == "draft":
        out(json.dumps(draft(argv[1])))
        return 0
    return upload(argv[1], out)
