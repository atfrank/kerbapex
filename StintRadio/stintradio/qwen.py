"""The Qwen voice (free, on this PC's graphics card): Qwen3-TTS, which says anything in a voice given by one short recording.
`python -m stintradio qwen status | say "text" out.wav | record`.

It runs as a program of its own (tts-server of qwentts.cpp) that StintRadio starts and talks to on this PC only. The graphics
card is the game's: the server runs at the lowest graphics priority Windows gives, one sentence at a time, and what comes
back all race long is recorded beforehand (`record`), so little is made while driving."""
from __future__ import annotations

import base64
import ctypes
import itertools
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Optional

from .config import data_dir

FLAGS = 0x08000000 if sys.platform == "win32" else 0
BELOW_NORMAL = 0x00004000 if sys.platform == "win32" else 0
MODEL, CODEC = "models/qwen-talker-1.7b-base-Q8_0.gguf", "models/qwen-tokenizer-12hz-Q8_0.gguf"
SERVER = "build-vk/tts-server.exe"
RATE = 24000
FRAMES = 12.5                                    # of speech a second, as the model counts it


def root() -> Path:
    return data_dir() / "qwen"


def installed(voice: str = "lively") -> bool:
    return all((root() / f).is_file() for f in (SERVER, MODEL, CODEC, f"voices/{voice}.wav"))


def reference(voice: str) -> tuple[bytes, str]:
    """The recording the voice is taken from, and the words said in it (<voice>.txt, else ref.txt)."""
    d = root() / "voices"
    words = next((f for f in (d / f"{voice}.txt", d / "ref.txt") if f.is_file()), None)
    if words is None:
        raise OSError(f"the words of the recording {voice}.wav are missing ({voice}.txt)")
    return (d / f"{voice}.wav").read_bytes(), words.read_text(encoding="utf-8").strip()


def longest(text: str) -> float:
    """More seconds than anyone needs for the text: longer than this and the model rambled."""
    return 1.6 + len(text) / 7.0


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tie(proc) -> Optional[int]:
    """Windows ends the server with StintRadio, however StintRadio ends: left behind it would keep 3 GB of the graphics card."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                    ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Limits(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job, lim = k.CreateJobObjectW(None, None), Limits()
    lim.basic.flags = 0x2000                                 # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = job and k.SetInformationJobObject(job, 9, ctypes.byref(lim), ctypes.sizeof(lim)) and k.AssignProcessToJobObject(job, int(proc._handle))
    return job if ok else None                               # the handle stays open as long as StintRadio runs


def yield_graphics(proc) -> bool:
    """The game's frames go first: the server's graphics work gets the lowest priority."""
    if sys.platform != "win32":
        return False
    try:
        f = ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass
        f.argtypes, f.restype = [ctypes.c_void_p, ctypes.c_int], ctypes.c_long
        return f(int(proc._handle), 0) == 0                  # 0: idle
    except (OSError, AttributeError):
        return False


class QwenVoice:
    """The same calls as radio.KokoroVoice: speak, warm, close."""
    name = "Qwen"
    TAKES = (11, 23)                                         # other takes of each countdown word: the same voice said again

    def __init__(self, voice: str = "lively", timeout: float = 30.0):
        self.voice, self.timeout = voice, timeout
        self.proc: Optional[subprocess.Popen] = None
        self.lock = threading.Lock()
        self.last_secs = 0.0
        self.polite = False
        self._job = None
        self._url = ""

    @property
    def tag(self) -> str:
        return f"qwen_{self.voice}"

    def _command(self, port: int) -> list:
        if not installed(self.voice):
            raise OSError(f"the Qwen voice {self.voice} is not installed (python -m stintradio qwen status)")
        r = root()
        return [str(r / SERVER), "--device", "Vulkan0", "--model", str(r / MODEL), "--codec", str(r / CODEC), "--lang", "English",
                "--host", "127.0.0.1", "--port", str(port)]

    def _post(self, path: str, body: dict, timeout: float) -> bytes:
        req = urllib.request.Request(self._url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Qwen refused: {e.read()[:150].decode(errors='replace')}") from e

    def _start(self) -> None:
        wav, words = reference(self.voice) if installed(self.voice) else (b"", "")
        port = free_port()
        cmd = self._command(port)
        self._url = f"http://127.0.0.1:{port}"
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=FLAGS | BELOW_NORMAL)
        try:
            self._job = tie(self.proc)
            end = time.monotonic() + 60.0
            while True:
                try:
                    with urllib.request.urlopen(self._url + "/v1/audio/voices", timeout=2) as r:
                        r.read()
                    break
                except OSError:
                    if self.proc.poll() is not None or time.monotonic() > end:
                        raise RuntimeError("Qwen did not start") from None
                    time.sleep(0.1)
            self._post("/v1/audio/voices", {"name": self.voice, "ref_text": words, "wav_b64": base64.b64encode(wav).decode()}, 60.0)
            self.polite = yield_graphics(self.proc)          # Windows refuses it before the server has opened the card
        except Exception:
            self._end()                                      # half started is not started
            raise

    def _ready(self) -> None:
        if self.proc is None or self.proc.poll() is not None:
            self._start()

    def speak(self, text: str, out: Path, exaggeration: float = 0.5, take: int = 0) -> None:
        with self.lock:
            self._ready()
            t, limit = time.monotonic(), longest(text)
            seeds = [self.TAKES[take - 1] if take else 42, 101, 202]
            for seed in seeds:
                try:
                    pcm = self._post("/v1/audio/speech", {
                        "input": text, "voice": self.voice, "language": "English", "response_format": "pcm", "seed": seed,
                        "max_new_tokens": int(limit * FRAMES) + 2}, self.timeout)
                except OSError as e:                         # no answer: a new one for the next sentence
                    self._end()
                    raise RuntimeError(f"Qwen stopped: {e}") from e
                secs = len(pcm) / 2 / RATE
                if 0.15 < secs < limit:                      # neither nothing nor rambling on: that take is good
                    break
            else:
                raise RuntimeError(f"Qwen could not say: {text[:60]}")
            with wave.open(str(out), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(pcm)
            self.last_secs = round(time.monotonic() - t, 2)

    def warm(self) -> None:
        """Load the model in the background now, so the first sentence does not wait for it."""
        def work():
            try:
                with self.lock:
                    self._ready()
            except Exception:                                # the first sentence tries again and reports what is wrong
                pass
        threading.Thread(target=work, daemon=True).start()

    def _end(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        if self._job:
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self._job))
        self.proc = self._job = None

    def close(self) -> None:
        self._end()


def common(driver: str = "") -> list[str]:
    """What the engineer says again and again, in all its wordings: recorded beforehand, so it costs nothing in the race."""
    from .engineer import words
    from .service import LiveService
    from .wording import LINES, Wording

    def ways(text: str) -> list[str]:
        for pat, more in LINES:
            if pat.fullmatch(text):
                w = Wording(0)
                return [w.vary(text) for _ in range(len(more) + 1)]      # a full round has each way once
        return [text]
    calls = [re.sub(r"\\(.)", r"\1", pat.pattern) for pat, _ in LINES if not re.search(r"(?<!\\)\(", pat.pattern)]
    calls += ["Session stopped.", "Pits are open.", "Pits are closed.", "No fuel needed, you can get to the end.",
              "That's the fuel saved, you'll make the flag. You can push again."]
    said = list(LiveService.CHECKING) + ["Go ahead."]
    if driver:
        calls += [f"Go ahead, {driver}.", f"I'm with you, {driver}."]
    for t in calls:
        for way in ways(t):
            said.append(way)
            if driver and driver not in way:
                said.append(f"{driver}, {way if way[:2].isupper() else way[:1].lower() + way[1:]}")
    more = [f"Turn {words(n)}." for n in range(1, 21)] + [f"{w} P{n}." for n in range(1, 21) for w in ("Up to", "Down to")]
    more += [f"{words(n).capitalize()} {u} to go." for n in (2, 3, 5, 10, 15, 20, 30) for u in ("laps", "minutes")]
    said += itertools.chain.from_iterable(ways(t) for t in more)
    return list(dict.fromkeys(said))


def record(say=print) -> int:
    """Makes the countdown words and the common calls, as the engineer will play them. Not while a game is being driven."""
    from . import voice as V
    from .config import Settings
    from .radio import Radio
    s = Settings.load()
    c = s.live
    v = QwenVoice(c.qwen_voice)
    radio = Radio("qwen", None, c.engineer_model, c.radio_effect, chatterbox=v)
    todo, made, t0 = common(c.driver_name), 0, time.monotonic()
    try:
        folder = V.make_clips_local(v, c.voice_boost_db)
        V.master_folder(V.radio_folder(folder) if c.radio_effect else folder, c.voice_drive_db)
        for i, text in enumerate(todo, 1):
            p = radio.make(text)
            if p is not None:
                V.master(p, c.voice_drive_db)
                made += 1
            if i % 50 == 0:
                say(f"{i} of {len(todo)}")
    finally:
        v.close()
    say(f"{made} of {len(todo)} calls recorded in {time.monotonic() - t0:.0f} s" + (f"; {radio.errors[0]}" if radio.errors else ""))
    return 0 if made == len(todo) else 1


def main(argv: list) -> int:
    from .config import Settings
    voice = Settings.load().live.qwen_voice
    what = argv[0] if argv else "status"
    if what == "status":
        for f in (SERVER, MODEL, CODEC, f"voices/{voice}.wav"):
            print(("ok       " if (root() / f).is_file() else "missing  ") + str(root() / f))
        return 0 if installed(voice) else 1
    if what == "record":
        return record()
    if what == "say" and len(argv) >= 3:
        v = QwenVoice(argv[3] if len(argv) > 3 else voice)
        try:
            v.speak(argv[1], Path(os.path.abspath(argv[2])))
            print(f"{argv[2]} ({v.last_secs} s to make)")
        except Exception as e:
            print(f"Qwen failed: {e}")
            return 1
        finally:
            v.close()
        return 0
    print('usage: python -m stintradio qwen status | record | say "text" out.wav [voice]')
    return 2
