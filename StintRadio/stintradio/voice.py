"""Spoken cues while driving: "brake in four... three... two... one... brake... second gear".

Speech made on the spot would arrive too late, so every phrase is made once as a short WAV with the Windows voice
(offline, no service involved) and cached; a player thread plays them in order and drops any that are already late.
The countdown is in seconds, from the car's distance to the reference lap's braking point and its current speed."""
from __future__ import annotations

import queue
import random
import urllib.parse
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .config import data_dir

NUMBERS = ["zero", "one", "two", "three", "four", "five", "six"]
ORDINALS = ["", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth"]


def phrases(countdown_from: int) -> dict[str, str]:
    """clip name -> text."""
    out = {f"brake_in_{n}": f"brake in {NUMBERS[n]}" for n in range(1, 7)}
    out.update({f"n{n}": NUMBERS[n] for n in range(1, 7)})
    out["brake"] = "brake"
    out["short_shift"] = "short shift"
    out["throttle"] = "throttle"
    out.update({f"gear{g}": f"{ORDINALS[g]} gear" for g in range(1, 9)})
    return out


def clip_dir(rate: int, boost: float = 0.0) -> Path:
    return data_dir() / "live_voice" / f"windows_rate{rate}_boost{boost:g}"


def make_clips(rate: int = 3, boost: float = 12.0, run=subprocess.run) -> Path:
    """Make any missing clips with the Windows voice (System.Speech), all in one PowerShell call, then trim and boost
    them (compressed and lifted close to full scale, so they carry over the engine)."""
    d = clip_dir(rate, boost)
    d.mkdir(parents=True, exist_ok=True)
    todo = {k: v for k, v in phrases(6).items() if not (d / f"{k}.wav").is_file()}
    if todo:
        lines = ["Add-Type -AssemblyName System.Speech", "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                 f"$s.Rate = {int(rate)}"]
        for k, text in todo.items():
            p = str(d / f"{k}.wav").replace("'", "''")
            lines += [f"$s.SetOutputToWaveFile('{p}')", f"$s.Speak('{text}')"]
        lines.append("$s.SetOutputToNull()")
        run(["powershell", "-NoProfile", "-Command", "; ".join(lines)], check=True, capture_output=True,
            creationflags=0x08000000 if sys.platform == "win32" else 0)
        for k in todo:                               # the Windows voice pads each phrase; every 0.1 s counts here
            _trim(d / f"{k}.wav", run, boost)
    return d


def eleven_dir(voice_id: str, boost: float) -> Path:
    return data_dir() / "live_voice" / f"eleven_{voice_id}_boost{boost:g}"


def make_clips_elevenlabs(cfg, boost: float = 12.0, post=None, run=subprocess.run) -> Path:
    """The same phrases in the user's ElevenLabs voice (commentary.elevenlabs_voice_id), made once and cached. The
    phrases (short fixed words, nothing about the user) are sent to ElevenLabs; the API key comes from the environment."""
    from driverdirector import tts
    d = eleven_dir(cfg.elevenlabs_voice_id, boost)
    d.mkdir(parents=True, exist_ok=True)
    todo = {k: v for k, v in phrases(6).items() if not (d / f"{k}.wav").is_file()}
    if not todo:
        return d
    key = tts.cloud_key("elevenlabs")
    post = post or tts._post_audio
    for k, text in todo.items():
        spoken = (text[0].upper() + text[1:]) + ("!" if k in ("brake", "short_shift", "throttle") else ".")
        body = {"text": spoken, "model_id": cfg.elevenlabs_model,
                "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.3, "speed": 1.15,
                                   "use_speaker_boost": True}}
        audio = post("https://api.elevenlabs.io/v1/text-to-speech/"
                     f"{urllib.parse.quote(cfg.elevenlabs_voice_id, safe='')}?output_format=mp3_44100_128",
                     {"xi-api-key": key}, body)
        mp3 = d / f"{k}.mp3"
        mp3.write_bytes(audio)
        _trim(mp3, run, boost, out=d / f"{k}.wav")
        mp3.unlink(missing_ok=True)
    return d


def cached_eleven(boost: float, prefer: str = "") -> Optional[Path]:
    """A complete set of ElevenLabs cue clips that is already on disk (the configured voice's if there, else the newest),
    for when new ones cannot be made. None if there is none."""
    root = data_dir() / "live_voice"
    need = ("brake.wav", "brake_in_1.wav", "n1.wav", "gear1.wav", "short_shift.wav")
    dirs = [d for d in root.glob(f"eleven_*_boost{boost:g}") if all((d / n).is_file() for n in need)]
    if not dirs:
        return None
    mine = [d for d in dirs if d.name == eleven_dir(prefer, boost).name]
    return mine[0] if mine else max(dirs, key=lambda d: d.stat().st_mtime)


def silent_folder() -> Path:
    """An empty cue folder: the player skips clips that are not there, so the cues stay quiet."""
    d = data_dir() / "live_voice" / "silent"
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_clips_local(cb, boost: float = 12.0, run=subprocess.run) -> Path:
    """The same phrases spoken by a voice made on this PC (`radio.ChatterboxVoice` or `radio.KokoroVoice`), made once and cached per
    voice, so the cues and the engineer's sentences are one voice."""
    d = data_dir() / "live_voice" / f"{cb.tag}_boost{boost:g}_v2"      # v2: every take in the engineer's own voice
    d.mkdir(parents=True, exist_ok=True)
    for k, text in phrases(6).items():
        if (d / f"{k}.wav").is_file():
            continue
        spoken = (text[0].upper() + text[1:]) + ("!" if k in ("brake", "short_shift", "throttle") else ".")
        raw = d / f"{k}.raw.wav"
        cb.speak(spoken, raw, exaggeration=0.6)
        _trim(raw, run, boost, out=d / f"{k}.wav")
        raw.unlink(missing_ok=True)
    for n in range(1, len(getattr(cb, "TAKES", ())) + 1):          # more takes of each, so no two countdowns sound the same
        for k, text in phrases(6).items():
            out = d / f"{k}~{n}.wav"
            if not out.is_file():
                spoken = {"brake": ("Brake now!", "Brakes!")[(n - 1) % 2]}.get(k) or (
                    text[0].upper() + text[1:] + ("!" if k in ("short_shift", "throttle") else "."))
                raw = d / f"{k}~{n}.raw.wav"
                cb.speak(spoken, raw, exaggeration=0.6, take=n)
                _trim(raw, run, boost, out=out)
                raw.unlink(missing_ok=True)
    return d


def _trim(wav: Path, run=subprocess.run, boost: float = 0.0, out: Optional[Path] = None) -> None:
    from driverdirector.compose import ffmpeg_bin
    import wave as _wave
    tmp = wav.with_suffix(".trim.wav")
    flags = 0x08000000 if sys.platform == "win32" else 0
    # silence is only ever cut from the very start and (reversed) the very end: a pause inside a word ("o-ne") stays
    lead = "silenceremove=start_periods=1:start_threshold={t}dB:start_silence=0.02"
    ends = f"{lead.format(t=-45)},areverse,{lead.format(t=-45)},areverse"
    loud = (f",apad=pad_dur=0.4,loudnorm=I={-24 + min(boost, 18):g}:TP=-0.5:LRA=4,volume={max(0.0, boost - 6):g}dB,"
            f"alimiter=limit=0.94:attack=0.5:release=15:level=false,areverse,{lead.format(t=-50)},areverse"
            if boost > 0 else "")
    try:
        run([ffmpeg_bin(), "-loglevel", "error", "-y", "-i", str(wav), "-af", ends + loud + ",aresample=44100",
             str(tmp)], check=True, capture_output=True, creationflags=flags)
        with _wave.open(str(tmp)) as w:
            if w.getnframes() / max(1, w.getframerate()) < 0.15:
                raise OSError("trimming removed the speech")
        tmp.replace(out or wav)
    except (OSError, subprocess.CalledProcessError):
        tmp.unlink(missing_ok=True)                  # keep the clip whole rather than lose it
        if out is not None and not out.is_file():
            run([ffmpeg_bin(), "-loglevel", "error", "-y", "-i", str(wav), str(out)], check=True,
                capture_output=True, creationflags=flags)


def master(src: Path, drive: float = 6.0, run=subprocess.run) -> Path:
    """A louder copy of a cue (next to it, in a folder named for the drive): compressed hard, pushed into a soft clip and
    limited, which lifts the average level some 5 dB over what level-matching alone reaches and keeps the 2-3 kHz speech
    band forward, so it carries over the engine. Made once; clips are never changed. 0 = use the clip as it is."""
    if drive <= 0:
        return src
    from driverdirector.compose import ffmpeg_bin
    out = src.parent / f"master{drive:g}" / src.name
    if out.is_file():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    chain = ("highpass=f=200,equalizer=f=2600:t=q:w=0.9:g=4,acompressor=threshold=-26dB:ratio=8:attack=1:release=40:makeup=8,"
             f"volume={drive:g}dB,asoftclip=type=tanh,alimiter=limit=0.97:level=false,volume=-1.2dB")
    tmp = out.with_suffix(".tmp.wav")
    try:
        run([ffmpeg_bin(), "-loglevel", "error", "-y", "-i", str(src), "-af", chain, "-ar", "44100", str(tmp)],
            check=True, capture_output=True, creationflags=0x08000000 if sys.platform == "win32" else 0)
        tmp.replace(out)
        return out
    except (OSError, subprocess.CalledProcessError):
        tmp.unlink(missing_ok=True)
        return src


def master_folder(folder: Path, drive: float = 6.0, run=subprocess.run) -> Path:
    """Every cue in a folder, mastered (see `master`); the folder the player should use."""
    if drive <= 0:
        return folder
    for p in folder.glob("*.wav"):
        master(p, drive, run)
    return folder / f"master{drive:g}"


CUE_RADIO = "highpass=f=320,lowpass=f=3300,acompressor=threshold=-22dB:ratio=5:attack=2:release=80,alimiter=limit=0.94:level=false"


def radio_folder(folder: Path, run=subprocess.run) -> Path:
    """The cues through the same team radio as the engineer's sentences (radio.RADIO), so that both are one person on one channel. Made
    once; without the noise before and after, which would come between the numbers. A cue that cannot be made stays as it was."""
    from driverdirector.compose import ffmpeg_bin
    out = folder / "radio"
    out.mkdir(parents=True, exist_ok=True)
    for p in folder.glob("*.wav"):
        o = out / p.name
        if o.is_file():
            continue
        tmp = o.with_suffix(".tmp.wav")
        try:
            run([ffmpeg_bin(), "-loglevel", "error", "-y", "-i", str(p), "-af", CUE_RADIO, "-ar", "44100", str(tmp)], check=True,
                capture_output=True, creationflags=0x08000000 if sys.platform == "win32" else 0)
            tmp.replace(o)
        except (OSError, subprocess.CalledProcessError):
            tmp.unlink(missing_ok=True)
            o.write_bytes(p.read_bytes())
    return out


OUTPUT = ""                     # live.audio_out: part of a sound output's name ("G325"); blank = the Windows default output
_stop_evt = threading.Event()


def output_devices() -> list[str]:
    """The sound outputs Windows offers to waveOut, in device-number order (names are cut to 31 characters by Windows)."""
    import ctypes

    class CAPS(ctypes.Structure):
        _fields_ = [("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort), ("vDriverVersion", ctypes.c_uint),
                    ("szPname", ctypes.c_wchar * 32), ("dwFormats", ctypes.c_uint), ("wChannels", ctypes.c_ushort),
                    ("wReserved1", ctypes.c_ushort), ("dwSupport", ctypes.c_uint)]
    wm, out = ctypes.windll.winmm, []
    for i in range(wm.waveOutGetNumDevs()):
        c = CAPS()
        out.append(c.szPname if wm.waveOutGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)) == 0 else "")
    return out


def output_index(name: str) -> Optional[int]:
    """The waveOut device whose name contains `name` (case ignored), or None (then the Windows default is used)."""
    n = (name or "").strip().lower()
    if not n or sys.platform != "win32":
        return None
    try:
        return next((i for i, d in enumerate(output_devices()) if n in d.lower()), None)
    except Exception:
        return None


def play_pcm(data: bytes, rate: int, channels: int, width: int, device: int) -> None:
    """16-bit (or 8-bit) PCM on one waveOut device; returns when it has played or `_stop_sync` cut it off."""
    import ctypes
    from ctypes import wintypes

    class FMT(ctypes.Structure):
        _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                    ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                    ("cbSize", wintypes.WORD)]

    class HDR(ctypes.Structure):
        _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD), ("dwBytesRecorded", wintypes.DWORD),
                    ("dwUser", ctypes.c_size_t), ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                    ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]
    wm = ctypes.windll.winmm
    wm.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint, ctypes.POINTER(FMT), ctypes.c_size_t,
                               ctypes.c_size_t, wintypes.DWORD]
    for f in ("waveOutPrepareHeader", "waveOutWrite", "waveOutUnprepareHeader"):
        getattr(wm, f).argtypes = [ctypes.c_void_p, ctypes.POINTER(HDR), ctypes.c_uint]
    wm.waveOutReset.argtypes = wm.waveOutClose.argtypes = [ctypes.c_void_p]
    block = channels * width
    fmt = FMT(1, channels, rate, rate * block, block, width * 8, 0)
    h = ctypes.c_void_p()
    if wm.waveOutOpen(ctypes.byref(h), device, ctypes.byref(fmt), 0, 0, 0) != 0:
        raise OSError(f"cannot open sound output {device}")
    buf = ctypes.create_string_buffer(data, len(data))
    hdr = HDR(ctypes.cast(buf, ctypes.c_void_p), len(data), 0, 0, 0, 0, None, 0)
    try:
        wm.waveOutPrepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        wm.waveOutWrite(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        while not hdr.dwFlags & 1:                            # WHDR_DONE
            if _stop_evt.wait(0.01):
                wm.waveOutReset(h)
                break
        wm.waveOutReset(h)
        wm.waveOutUnprepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
    finally:
        wm.waveOutClose(h)


def _stop_sync() -> None:
    _stop_evt.set()
    import winsound
    winsound.PlaySound(None, winsound.SND_PURGE)


def _play_sync(path: str) -> None:
    _stop_evt.clear()
    dev = output_index(OUTPUT)
    if dev is not None:
        try:
            import wave
            with wave.open(path, "rb") as w:
                if w.getcomptype() == "NONE" and w.getsampwidth() in (1, 2):
                    play_pcm(w.readframes(w.getnframes()), w.getframerate(), w.getnchannels(), w.getsampwidth(), dev)
                    return
        except Exception as e:
            play_log(f"audio_out {OUTPUT!r} failed, default output used: {str(e)[:120]}")
    import winsound
    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NODEFAULT)


def tone(freq: float, ms: int) -> None:
    """A short beep on the chosen output (the push-to-talk tones); the Windows beep when no output is chosen."""
    dev = output_index(OUTPUT)
    if dev is None:
        import winsound
        winsound.Beep(int(freq), ms)
        return
    import math
    import struct
    rate, n = 44100, int(44100 * ms / 1000)
    fade = max(1, int(rate * 0.005))
    lead = bytes(2 * int(rate * 0.15))              # a wireless headset wakes up on the first sound: let it wake on silence
    data = lead + b"".join(struct.pack("<h", int(12000 * min(1.0, i / fade, (n - i) / fade) * math.sin(2 * math.pi * freq * i / rate)))
                    for i in range(n))
    play_pcm(data, rate, 1, 2, dev)


def play_log(line: str) -> None:
    """One line in the StintRadio data folder's audio.log (wall-clock time first): what was played, so a voice that is heard
    can be matched to the sound that made it. Best effort; the file is cut back when it grows past 1 MB."""
    try:
        from .config import data_dir
        p = data_dir() / "audio.log"
        if p.exists() and p.stat().st_size > 1_000_000:
            p.write_text("".join(p.read_text(encoding="utf-8", errors="replace").splitlines(True)[-2000:]), encoding="utf-8")
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} {line}\n")
    except OSError:
        pass


class Speaker:
    """The one audio channel (Windows plays one sound at a time). Countdown clips (`say`) go out at once, in order, and
    are dropped when `stale` seconds late. Radio calls (`say_file`) wait until `gate()` says it is quiet (a straight)
    and are dropped when they expire. The most urgent ready item plays first.

    One person speaks here: a cue is only begun when `free()`, and once a countdown has begun nothing else starts until its
    "brake" (`HOLD_S` after each number)."""
    HOLD_S = 1.6

    def __init__(self, folder: Path, play: Callable[[str], None] = _play_sync, stale: float = 0.6,
                 now: Callable[[], float] = time.monotonic, stop: Callable[[], None] = _stop_sync, ducker=None):
        self.folder, self.play, self.stale, self.now, self.stop_play = folder, play, stale, now, stop
        self.ducker = ducker                 # turns the game down while something is said (ducking.Ducker), or None
        self.epoch = 0               # counts interruptions: a call made before one is dropped when it arrives after it
        self.items: list[dict] = []
        self.takes: dict = {}
        self.last_take: dict = {}
        self.lock = threading.Lock()
        self.said: list[str] = []
        self.speaking = False        # something is being played now
        self.hold_until = -1e9       # a countdown is going on until then
        self._n = 0
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _add(self, path: Path, name: str, prio: int, expires: float, gate, heard=None) -> None:
        with self.lock:
            self._n += 1
            self.items.append({"path": path, "name": name, "prio": prio, "until": self.now() + expires,
                               "gate": gate, "n": self._n, "secs": _secs(path) if gate is not None else 0.0, "heard": heard})

    def say(self, clip: str) -> None:
        self._add(self._take(clip), clip, -1, self.stale, None)
        counting = clip.startswith("brake_in_") or (clip[:1] == "n" and clip[1:].isdigit())
        self.hold_until = self.now() + self.HOLD_S if counting else -1e9

    def free(self) -> bool:
        """Nothing is being said, about to be said, or being counted down."""
        with self.lock:
            now = self.now()
            return not self.speaking and now >= self.hold_until and not any(i["gate"] is None and i["until"] >= now for i in self.items)

    def _take(self, clip: str) -> Path:
        """One of the takes of a cue ("n1.wav", "n1~1.wav", ...), not the one used last time."""
        if clip not in self.takes:
            self.takes[clip] = [self.folder / f"{clip}.wav", *sorted(self.folder.glob(f"{clip}~*.wav"))]
        t = self.takes[clip]
        pick = random.choice([p for p in t if p != self.last_take.get(clip)] or t)
        self.last_take[clip] = pick
        return pick

    def say_file(self, path: Path, prio: int = 1, expires: float = 20.0, gate=None, name: str = "", heard=None) -> None:
        """`heard()` is called once the clip has been played, never when it was dropped."""
        self._add(Path(path), name or Path(path).stem, prio, expires, gate, heard)

    def interrupt(self) -> None:
        """Cut off what is being said and forget everything waiting (the driver is about to speak)."""
        with self.lock:
            self.epoch += 1
            self.items.clear()
            self.hold_until = -1e9
        try:
            self.stop_play()
        except Exception:
            pass

    def _next(self) -> Optional[dict]:
        with self.lock:
            now = self.now()
            self.items = [i for i in self.items if i["until"] >= now]
            counting = now < self.hold_until             # only the rest of the countdown
            ready = [i for i in self.items if (i["prio"] < 0 or not counting) and (i["gate"] is None or _safe(i["gate"], i["secs"]))]
            if not ready:
                return None
            pick = min(ready, key=lambda i: (i["prio"], i["n"]))
            self.items.remove(pick)
            self.speaking = True
            return pick

    def _run(self) -> None:
        while True:
            item = self._next()
            if item is None:
                time.sleep(0.03)
                continue
            if item["path"].is_file():
                self.said.append(item["name"])
                play_log(f"play {item['name']} ({item['path'].parent.name}/{item['path'].name}, prio {item['prio']})")
                if self.ducker:
                    self.ducker.hold()
                try:
                    self.play(str(item["path"]))
                    if item["heard"] is not None:
                        item["heard"]()
                except Exception as e:
                    play_log(f"play FAILED {item['name']}: {type(e).__name__}")
                finally:
                    if self.ducker:
                        self.ducker.release()
                play_log(f"done {item['name']}")
            self.speaking = False


def _safe(gate, secs: float = 0.0) -> bool:
    """Ask the gate whether a clip of `secs` seconds can be said now."""
    try:
        return bool(gate(secs))
    except TypeError:
        return bool(gate())
    except Exception:
        return False


def _secs(path: Path) -> float:
    import wave
    try:
        with wave.open(str(path)) as w:
            return w.getnframes() / max(1, w.getframerate())
    except (OSError, EOFError, wave.Error):
        return 2.5


class BrakeCues:
    """Decides when to say what. `due(...)` is called every reading with the next corners; it returns the clips to say
    now (each at most once per pass of a corner)."""
    KNOWN = 4                                 # with variety: the full count only for this many passes of a corner

    def __init__(self, countdown_from: int = 4, speak_gear: bool = True, lead: float = 0.15, variety: bool = False,
                 seed: Optional[int] = None):
        self.n = max(1, min(6, countdown_from))
        self.speak_gear = speak_gear
        self.lead = lead                      # say each a touch early: the voice takes a moment to start
        self.variety = variety                # a different countdown each time: full, from three or two, or just "brake"
        self.rng = random.Random(seed)
        self.plans: dict = {}                 # corner -> (where this pass's countdown starts, whether to say the gear)
        self.done: set = set()
        self.skipped: set = set()             # corners not called on this pass: the engineer was talking when it was time
        self.begun: dict = {}                 # corner -> the speaker's epoch when its call began
        self.passes: dict = {}                # corner -> how often it was counted down: once it is known, the countdowns get shorter

    def due(self, dist: float, speed_kmh: float, track_len: float, corners, free: bool = True, epoch: int = 0) -> list[str]:
        """`free`: the engineer is silent now. A call that cannot begin on time because he is talking is skipped for this pass, all
        of it: never late, never from the middle. `epoch`: Speaker.epoch; a call the driver cut off is not taken up again."""
        out: list[str] = []
        v = speed_kmh / 3.6
        for c in corners:
            if c.brake is None:
                continue
            ahead = (c.brake - dist) % track_len if track_len else c.brake - dist
            since_apex = (dist - c.apex) % track_len if track_len else dist - c.apex
            if 0 <= since_apex < 120:                   # through the corner: ready to count it down next lap
                self.done = {k for k in self.done if k[0] != c.n}
                self.plans.pop(c.n, None)
                self.begun.pop(c.n, None)
                self.skipped.discard(c.n)
                continue
            if ahead < 0:
                continue
            if v < 60 / 3.6:                    # too slow for a countdown to mean anything (pits, a spin)
                continue
            eta = ahead / v
            start, gear_on = self.n, True
            if self.variety:
                if c.n not in self.plans:
                    self.passes[c.n] = self.passes.get(c.n, 0) + 1
                    known = self.passes[c.n] > self.KNOWN
                    self.plans[c.n] = (self.rng.choice([min(self.n, 3), min(self.n, 2), min(self.n, 2), 0] if known else
                                                       [self.n, self.n, min(self.n, 3), min(self.n, 2), 0]),
                                       self.rng.random() < 0.6)
                start, gear_on = self.plans[c.n]
            for k in range(self.n, -1, -1):
                key = (c.n, k)
                if k > start or key in self.done or eta > k + self.lead or eta < k - 0.7 or c.n in self.skipped:
                    continue
                if c.n not in self.begun:
                    if k >= 2 and eta < k - 0.3:             # late for this number: begin at the next one, so none is left out
                        continue
                    if not free or out:
                        self.skipped.add(c.n)
                        continue
                    if k == 1 and start > 1:                 # came in too late for a countdown: just "brake"
                        self.done.add(key)
                        continue
                    self.begun[c.n] = epoch
                    start = min(start, k)                    # a countdown always begins with "brake in ..."
                elif self.begun[c.n] != epoch:
                    self.skipped.add(c.n)
                    continue
                self.done.add(key)
                if k == 0:
                    out.append("brake")
                    if self.speak_gear and gear_on and c.gear:
                        out.append(f"gear{c.gear}")
                elif k == start:
                    out.append(f"brake_in_{k}")
                else:
                    out.append(f"n{k}")
        return out

    def throttle_due(self, dist: float, speed_kmh: float, throttle: float, track_len: float, corners) -> list[str]:
        """"throttle" a moment before the point where the reference gets back on the power after the apex, once per pass,
        if the driver is not on it yet."""
        out: list[str] = []
        v = max(speed_kmh / 3.6, 1.0)
        for c in corners:
            if c.throttle_at is None:
                continue
            ahead = (c.throttle_at - dist) % track_len if track_len else c.throttle_at - dist
            key = ("thr", c.n)
            if track_len and ahead > track_len - 150:           # just passed it: ready for the next lap
                self.done.discard(key)
                continue
            if key in self.done:
                continue
            if ahead / v <= self.lead + 0.1:
                self.done.add(key)
                if throttle < 30:
                    out.append("throttle")
        return out

    def shift_due(self, dist: float, speed_kmh: float, gear: int, track_len: float, shifts) -> list[str]:
        """"short shift" just before the point where the reference changes up early (for traction), if the car is
        still in the gear the reference shifts out of. Once per pass."""
        out: list[str] = []
        v = max(speed_kmh / 3.6, 1.0)
        for sh in shifts:
            ahead = (sh.dist - dist) % track_len if track_len else sh.dist - dist
            key = ("shift", round(sh.dist))
            if track_len and ahead > track_len - 200:          # just passed it: ready for the next lap
                self.done.discard(key)
                continue
            if key in self.done or gear != sh.from_gear:
                continue
            if ahead / v <= self.lead + 0.25:                   # the voice takes a moment; say it a touch early
                self.done.add(key)
                out.append("short_shift")
        return out
