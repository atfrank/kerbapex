"""The engineer's radio: a sentence is spoken (the user's ElevenLabs voice with its fast model, else the Windows voice),
made to sound like team radio (narrow band, a little compression, a click of noise either side) and cached by its text,
so a repeated call costs nothing the second time. Making it runs in the background; the player decides when to say it."""
from __future__ import annotations

import hashlib
import time
import json
import os
import queue
import re
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path
from typing import Callable, Optional

from .config import data_dir

FLAGS = 0x08000000 if sys.platform == "win32" else 0
RADIO = ("highpass=f=320,lowpass=f=3300,acompressor=threshold=-22dB:ratio=5:attack=2:release=80,"
         "loudnorm=I=-12:TP=-0.8:LRA=5,volume=4dB,alimiter=limit=0.93:level=false")


_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
         "eighteen nineteen").split()
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
PLACE = re.compile(r"(?:\b[Pp]osition )?\bP(\d{1,2})\b")


def number_words(n: int) -> str:
    """1 to 99 as a person says it: sixteen, twenty-six."""
    if n < 20:
        return _ONES[n]
    t, o = divmod(n, 10)
    return _TENS[t] + ("" if o == 0 else "-" + _ONES[o])


def speakable(text: str) -> str:
    """What the voice says. The text on screen keeps 'P18'; spoken, a place is 'position eighteen', never 'one point eight'."""
    return PLACE.sub(lambda m: "position " + number_words(int(m.group(1))), text)


def radio_dir() -> Path:
    return data_dir() / "live_voice" / "radio"


def _ff() -> str:
    from driverdirector.compose import ffmpeg_bin
    return ffmpeg_bin()


def radio_filter(src: Path, out: Path, effect: bool = True, run=subprocess.run) -> Path:
    """Band-limit and level the speech; with `effect`, a short burst of radio noise before and after it."""
    if effect:
        fc = (f"anoisesrc=d=0.07:c=pink:a=0.25,highpass=f=800,lowpass=f=3000,aresample=44100[n1];"
              f"anoisesrc=d=0.09:c=pink:a=0.2,highpass=f=800,lowpass=f=3000,aresample=44100[n2];"
              f"[0:a]aresample=44100,aformat=channel_layouts=mono,{RADIO}[v];[n1][v][n2]concat=n=3:v=0:a=1[a]")
        cmd = [_ff(), "-loglevel", "error", "-y", "-i", str(src), "-filter_complex", fc, "-map", "[a]", "-ar", "44100",
               str(out)]
    else:
        cmd = [_ff(), "-loglevel", "error", "-y", "-i", str(src), "-af", "loudnorm=I=-12:TP=-0.8,volume=4dB,"
               "alimiter=limit=0.93:level=false", "-ar", "44100", str(out)]
    run(cmd, check=True, capture_output=True, creationflags=FLAGS)
    return out


SILENCE = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.03"


def pause_after(piece: str, last: bool = False) -> float:
    """The breath after a phrase when cached phrases are joined: short after the driver's name, a little longer at the end of
    a sentence, longest after a question or an exclamation; none after the last one."""
    if last:
        return 0.0
    p = piece.rstrip()
    if p.endswith(("?", "!")):
        return 0.30
    if p.endswith("."):
        return 0.24
    return 0.12                                              # "Bono," and anything without an end mark


def join_filter(pauses: list[float]) -> str:
    """ffmpeg filter that joins one input per phrase: each one's own leading and trailing silence trimmed (separately made
    phrases carry uneven gaps), a soft 15 ms fade at both ends so no click, then the pause given for it."""
    chains, labels = [], ""
    for i, pad in enumerate(pauses):
        c = (f"[{i}:a]aresample=44100,aformat=channel_layouts=mono,{SILENCE},areverse,{SILENCE},"
             f"afade=t=in:d=0.015,areverse,afade=t=in:d=0.015")
        if pad > 0:
            c += f",apad=pad_dur={pad:.2f}"
        chains.append(c + f"[p{i}]")
        labels += f"[p{i}]"
    return ";".join(chains) + f";{labels}concat=n={len(pauses)}:v=0:a=1[a]"


def join_phrases(files: list[Path], pieces: list[str], out: Path, run=subprocess.run) -> Path:
    """The phrases spoken as one sentence with natural pauses between them (a wav at `out`)."""
    args = [_ff(), "-loglevel", "error", "-y"]
    for f in files:
        args += ["-f", "mp3", "-i", str(f)]
    pauses = [pause_after(p, i == len(pieces) - 1) for i, p in enumerate(pieces)]
    run(args + ["-filter_complex", join_filter(pauses), "-map", "[a]", "-ar", "44100", "-f", "wav", str(out)],
        check=True, capture_output=True, creationflags=FLAGS)
    return out


def chatterbox_python() -> Optional[Path]:
    """The Python of LMU Director's Chatterbox runtime, if it is installed."""
    py = Path(os.environ.get("LOCALAPPDATA", "")) / "LMUTools" / "LMUDirector" / "Runtime" / "venv" / "Scripts" / "python.exe"
    return py if py.is_file() else None


def reference_clip(clips: Path, out: Path, run=subprocess.run) -> Optional[Path]:
    """A reference for the clone: the engineer's own countdown words (made once in the user's ElevenLabs voice, so already
    paid for) joined into one clip of about twelve seconds. None if there are none."""
    if out.is_file():
        return out
    files = sorted(clips.glob("*.wav"))
    if not files:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [_ff(), "-loglevel", "error", "-y"]
    for f in files:
        args += ["-i", str(f)]
    ins = "".join(f"[{i}:a]aresample=24000,aformat=channel_layouts=mono[a{i}];" for i in range(len(files)))
    cat = "".join(f"[a{i}]" for i in range(len(files)))
    run(args + ["-filter_complex", f"{ins}{cat}concat=n={len(files)}:v=0:a=1,atrim=0:14,loudnorm=I=-20[o]", "-map", "[o]",
                str(out)], check=True, capture_output=True, creationflags=FLAGS)
    return out


class ChatterboxVoice:
    """Chatterbox (free, on this PC) as a long-lived worker process: started on the first sentence, one sentence at a
    time. It runs at below-normal priority on a few threads so the game keeps its frames."""
    def __init__(self, voice: Optional[Path] = None, threads: int = 4, device: str = "cpu", timeout: float = 90.0):
        self.voice, self.threads, self.device, self.timeout = voice, threads, device, timeout
        self.proc: Optional[subprocess.Popen] = None
        self.lock = threading.Lock()
        self.last_secs = 0.0
        self._replies: "queue.Queue[dict]" = queue.Queue()
        self._n = 0

    name = "Chatterbox"

    @property
    def tag(self) -> str:
        """What makes this voice sound as it does, for the cache of its clips."""
        return f"chatterbox_{self.voice.stem if self.voice else 'default'}"

    def _command(self) -> tuple[list, dict]:
        """The worker's command line and environment."""
        py = chatterbox_python()
        if py is None:
            raise OSError("LMU Director's Chatterbox runtime was not found")
        root = py.parents[2]
        env = dict(os.environ, HF_HOME=str(root / "hf-cache"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                   PYTHONIOENCODING="utf-8")
        return [str(py), str(Path(__file__).with_name("chatterbox_server.py")), self.device, str(self.threads)], env

    def _job(self, text: str, exaggeration: float) -> dict:
        return {"text": text, "voice": str(self.voice) if self.voice else None, "exaggeration": exaggeration}

    def _start(self) -> None:
        cmd, env = self._command()
        low = 0x00004000 if sys.platform == "win32" else 0           # BELOW_NORMAL_PRIORITY_CLASS
        self.proc = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                     creationflags=FLAGS | low)
        self._replies = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self._replies), daemon=True).start()
        first = self._replies.get(timeout=self.timeout * 2)
        if not first.get("ready"):
            raise RuntimeError(f"{self.name} did not start: {first.get('error', '')}")

    def _read(self, proc, replies) -> None:
        for line in proc.stdout:                    # progress text shares the stream; answers start with @@
            if line.startswith("@@"):
                try:
                    replies.put(json.loads(line[2:]))
                except ValueError:
                    pass
        replies.put({"ok": False, "error": f"{self.name} stopped"})

    def speak(self, text: str, out: Path, exaggeration: float = 0.5) -> None:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self._n += 1
            job = {"id": self._n, "out": str(out), **self._job(text, exaggeration)}
            self.proc.stdin.write(json.dumps(job) + "\n")
            self.proc.stdin.flush()
            r = self._replies.get(timeout=self.timeout)
            if not r.get("ok"):
                raise RuntimeError(r.get("error", f"{self.name} failed"))
            self.last_secs = r.get("secs", 0.0)

    def close(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None


class KokoroVoice(ChatterboxVoice):
    """Kokoro (free, on this PC): a small model with ready-made voices, no cloning. The same kind of worker process as
    Chatterbox, from the environment `python -m stintradio kokoro install` makes."""
    name = "Kokoro"

    def __init__(self, voice: str = "bm_george", speed: float = 1.1, threads: int = 4, timeout: float = 30.0):
        super().__init__(None, threads, timeout=timeout)
        self.voice, self.speed = voice, min(2.0, max(0.5, speed))          # the range the model takes
        self.styling = threading.Lock()                                    # one sentence's style at a time
        self._style: dict = {}

    @property
    def tag(self) -> str:
        return f"kokoro_{self.voice}_{self.speed:g}"

    UP = ("am_fenrir:0.35", 1.12)                                  # livelier: a brighter voice mixed in, and quicker
    TAKES = (("", 1.06), ("", 0.97))                               # the other takes of each countdown word: the same voice, or the
                                                                   # braking calls sound like somebody else

    def _styled(self, blend: str, faster: float) -> dict:
        return {"voice": f"{self.voice}+{blend}" if blend else self.voice, "speed": round(min(2.0, self.speed * faster), 3)}

    def speak(self, text: str, out: Path, exaggeration: float = 0.5, mood: str = "", take: int = 0) -> None:
        with self.styling:
            self._style = self._styled(*self.TAKES[take - 1]) if take else self._styled(*self.UP) if mood == "up" else self._styled("", 1.0)
            super().speak(text, out, exaggeration)

    def _command(self) -> tuple[list, dict]:
        from . import kokoro_setup as K
        if not K.installed():
            raise OSError("Kokoro is not installed (python -m stintradio kokoro install)")
        # -I: this folder's own modules (config, voice, ...) must not stand in for the packages Kokoro imports
        return [str(K.python()), "-I", "-X", "utf8", str(Path(__file__).with_name("kokoro_server.py")),
                str(K.root() / K.MODEL), str(K.root() / K.VOICES), str(self.threads)], dict(os.environ)

    def _job(self, text: str, exaggeration: float) -> dict:
        return {"text": text, **self._style}

    def warm(self) -> None:
        """Load the model in the background now, so the first sentence does not wait for it."""
        def work():
            try:
                with self.lock:
                    if self.proc is None or self.proc.poll() is not None:
                        self._start()
            except Exception:                        # the first sentence tries again and reports what is wrong
                pass
        threading.Thread(target=work, daemon=True).start()


class Radio:
    def __init__(self, engine: str = "elevenlabs", commentary_cfg=None, model: str = "eleven_flash_v2_5",
                 effect: bool = True, rate: int = 2, post=None, run=subprocess.run, chatterbox: Optional[ChatterboxVoice] = None,
                 natural: bool = True):
        self.driver = ""                                          # the name the engineer puts in front of some calls (set by the service)
        self.natural = natural                                    # join cached phrases with trimmed silence and natural pauses
        self._eleven_off_until = 0.0                              # after a refusal for credits, ElevenLabs is not asked again for a while
        self.engine, self.cfg, self.model, self.effect, self.rate = engine, commentary_cfg, model, effect, rate
        self.post, self.run = post, run
        self.chatterbox = chatterbox                              # the voice made on this PC: ChatterboxVoice, KokoroVoice or QwenVoice
        self.errors: list[str] = []
        self.pacing_error = ""                                    # why natural pacing was switched off (falls back to plain joins)

    def path_for(self, text: str, mood: str = "") -> Path:
        if self.engine == "chatterbox":
            voice = "chatterbox" + (self.chatterbox.voice.name if self.chatterbox and self.chatterbox.voice else "")
        elif self.engine == "qwen":                               # the words carry the mood: one clip for both
            voice = self.chatterbox.tag if self.chatterbox else "qwen"
        elif self.engine == "kokoro":
            voice = (self.chatterbox.tag if self.chatterbox else "kokoro") + (f"|{mood}" if mood else "")
        else:
            voice = self.cfg.elevenlabs_voice_id if self.engine == "elevenlabs" and self.cfg else f"windows{self.rate}"
        paced = "|paced" if self.natural and self.engine == "elevenlabs" else ""     # only ElevenLabs clips are joined
        h = hashlib.sha1(f"{voice}|{self.model}|{self.effect}{paced}|{text}".encode()).hexdigest()[:16]
        return radio_dir() / f"{h}.wav"

    def make(self, text: str, mood: str = "") -> Optional[Path]:
        """The radio clip for `text` (made now, or from the cache). None if no voice could make it."""
        text = speakable(text)
        out = self.path_for(text, mood)
        if out.is_file():
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = out.with_suffix(".raw")
        try:
            if self.engine in ("chatterbox", "kokoro", "qwen"):
                if self.chatterbox is None:
                    return None
                try:
                    wav = raw.with_suffix(".cb.wav")
                    self.chatterbox.speak(text, wav, **({"mood": mood} if mood and self.engine == "kokoro" else {}))
                    wav.replace(raw)
                except Exception as e:                   # free voice only: no paid or generic fallback
                    self.errors.append(str(e)[:200])
                    raw.with_suffix(".cb.wav").unlink(missing_ok=True)
                    return None
            elif self.engine == "elevenlabs":
                if self.cfg is None:                     # no voice settings: silence, never a generic computer voice
                    self.errors.append("no ElevenLabs voice settings")
                    return None
                try:
                    if time.monotonic() < self._eleven_off_until:
                        raise RuntimeError("ElevenLabs paused after a refusal")
                    raw.write_bytes(self._pieces(text))
                except Exception as e:                   # the user's voice or nothing (the service then shows the sentence on the overlay)
                    if "paused" not in str(e):
                        self.errors.append(str(e)[:200])
                    if any(k in str(e) for k in ("quota_exceeded", " 401", " 403")):
                        self._eleven_off_until = time.monotonic() + 300.0       # no credits: do not ask again for five minutes
                    return None
            else:
                self._windows(text, raw)                 # only when the Windows voice was chosen on purpose
            radio_filter(raw, out, self.effect, self.run)
            return out
        except (OSError, subprocess.CalledProcessError) as e:
            self.errors.append(str(e)[:200])
            return None
        finally:
            raw.unlink(missing_ok=True)

    def pieces_of(self, text: str) -> list:
        """The sentence cut into phrases that come back again and again: the driver's name, then each sentence. Each is paid for
        once and kept, so a lap debrief only costs what is new in it (the lap time) and "Bono, brake later." costs nothing if
        "Brake later." is already there."""
        parts, rest = [], text.strip()
        d = (self.driver or "").strip()
        if d and rest.lower().startswith(d.lower() + ", "):
            parts.append(rest[:len(d)] + ",")
            rest = rest[len(d) + 2:]
        for s in re.split(r"(?<=[.!?])\s+", rest):
            s = s.strip()
            if s:
                parts.append(s if s[:2].isupper() else s[:1].upper() + s[1:])
        return parts or [text]

    def _pieces(self, text: str) -> bytes:
        """The spoken audio of `text` from cached phrases, asking ElevenLabs only for phrases not heard before (mp3 frames join as they are)."""
        d = radio_dir() / "phrases"
        d.mkdir(parents=True, exist_ok=True)
        audio = b""
        pieces, files = self.pieces_of(text), []
        for part in pieces:
            key = hashlib.sha1(f"{self.cfg.elevenlabs_voice_id}|{self.model}|{part}".encode()).hexdigest()[:16]
            f = d / f"{key}.mp3"
            if not f.is_file():
                tmp = f.with_suffix(".part")
                self._eleven(part, tmp)
                tmp.replace(f)                       # a phrase paid for stays, even if a later one of this sentence fails
            files.append(f)
            audio += f.read_bytes()
        if self.natural and not self.pacing_error and len(files) > 1:
            joined = d / f"join-{threading.get_ident()}.wav"
            try:
                return join_phrases(files, pieces, joined, self.run).read_bytes()
            except Exception as e:                   # never worse than before: the phrases butted together, and not tried
                self.pacing_error = str(e)[:150] or "failed"         # again (the voice still works, so not a voice error)
            finally:
                joined.unlink(missing_ok=True)
        return audio

    def _eleven(self, text: str, raw: Path) -> None:
        from driverdirector import tts
        post = self.post or tts._post_audio
        body = {"text": text, "model_id": self.model,
                "voice_settings": {"stability": 0.55, "similarity_boost": 0.8, "style": 0.15, "speed": 1.05,
                                   "use_speaker_boost": True}}
        audio = post("https://api.elevenlabs.io/v1/text-to-speech/"
                     f"{urllib.parse.quote(self.cfg.elevenlabs_voice_id, safe='')}?output_format=mp3_44100_128",
                     {"xi-api-key": tts.cloud_key("elevenlabs")}, body, tries=3, timeout=15.0)
        raw.write_bytes(audio)

    def _windows(self, text: str, raw: Path) -> None:
        p = str(raw.with_suffix(".wav")).replace("'", "''")
        t = text.replace("'", "''")
        self.run(["powershell", "-NoProfile", "-Command",
                  f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  f"$s.Rate = {int(self.rate)}; $s.SetOutputToWaveFile('{p}'); $s.Speak('{t}'); $s.SetOutputToNull()"],
                 check=True, capture_output=True, creationflags=FLAGS)
        raw.with_suffix(".wav").replace(raw)

    def submit(self, text: str, done: Callable[[Path], None], failed: Optional[Callable[[], None]] = None,
               mood: str = "") -> None:
        """Make the clip in the background and hand it to `done` when it is ready (`failed` if no voice could make it)."""
        def work():
            p = self.make(text, mood)
            if p is not None:
                done(p)
            elif failed is not None:
                failed()
        threading.Thread(target=work, daemon=True).start()
