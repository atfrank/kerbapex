"""Installs and tries the Kokoro voice (free, on this PC): `python -m stintradio kokoro install | status | say "text" out.wav`.

Kokoro gets a Python environment of its own under <data folder>/kokoro, with the model beside it. StintRadio only talks
to it as a separate process (kokoro_server.py), so none of its packages end up in StintRadio."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Optional

from .config import data_dir

FLAGS = 0x08000000 if sys.platform == "win32" else 0
PACKAGES = ["kokoro-onnx==0.7.0"]
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL, VOICES = "kokoro-v1.0.onnx", "voices-v1.0.bin"
FILES = {MODEL: (325532387, "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"), 
         VOICES: (28214398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d")}          # name -> (bytes, sha256)


def root() -> Path:
    return data_dir() / "kokoro"


def python() -> Optional[Path]:
    """The Python of Kokoro's own environment, if it is there."""
    v = root() / "venv"
    py = v / "Scripts" / "python.exe" if sys.platform == "win32" else v / "bin" / "python"
    return py if py.is_file() else None


def installed() -> bool:
    return python() is not None and (root() / "installed.txt").is_file() and all(
        (root() / n).is_file() and (root() / n).stat().st_size == size for n, (size, _) in FILES.items())


def _base_python() -> list:
    """The Python that makes the environment: this one, or in the packaged app (which has none) the Windows launcher's."""
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    py = shutil.which("py")
    if py is None:
        raise OSError("Kokoro needs Python 3.10 or newer from python.org")
    return [py, "-3"]


def fetch(name: str, size: int, sha: str, opener=urllib.request.urlopen) -> Path:
    """Download one model file; it only gets its real name once its size and checksum are right."""
    out = root() / name
    if out.is_file() and out.stat().st_size == size:
        return out
    part = out.with_name(name + ".part")
    h, n = hashlib.sha256(), 0
    try:
        with opener(RELEASE + name, timeout=60) as r, part.open("wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                h.update(chunk)
                n += len(chunk)
        if n != size or (sha and h.hexdigest() != sha):
            raise OSError(f"{name} did not download correctly ({n} of {size} bytes, or a wrong checksum)")
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    return out


def install(say=print) -> None:
    if installed():
        say("Kokoro is already installed.")
        return
    d = root()
    d.mkdir(parents=True, exist_ok=True)
    done = d / "installed.txt"
    done.unlink(missing_ok=True)
    if python() is None:
        say("Making Kokoro's Python environment…")
        subprocess.run([*_base_python(), "-m", "venv", str(d / "venv")], check=True, creationflags=FLAGS)
    say("Installing " + ", ".join(PACKAGES) + "…")
    subprocess.run([str(python()), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *PACKAGES],
                   check=True, creationflags=FLAGS)
    for name, (size, sha) in FILES.items():
        say(f"Downloading {name} ({size / 1e6:.0f} MB)…")
        fetch(name, size, sha)
    done.write_text("\n".join(PACKAGES), encoding="utf-8")
    say(f"Kokoro is installed in {d}")


def main(argv: list) -> int:
    what = argv[0] if argv else "status"
    if what == "install":
        try:
            install()
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"Kokoro was not installed: {e}")
            return 1
        return 0
    if what == "status":
        print("Kokoro is installed." if installed() else "Kokoro is not installed: python -m stintradio kokoro install")
        return 0 if installed() else 1
    if what == "say" and len(argv) >= 3:
        from .config import Settings
        from .radio import KokoroVoice
        c = Settings.load().live
        v = KokoroVoice(argv[3] if len(argv) > 3 else c.kokoro_voice, c.kokoro_speed, c.kokoro_threads)
        try:
            v.speak(argv[1], Path(os.path.abspath(argv[2])))
            print(f"{argv[2]} ({v.last_secs} s to make)")
        except Exception as e:
            print(f"Kokoro failed: {e}")
            return 1
        finally:
            v.close()
        return 0
    print('usage: python -m stintradio kokoro install | status | say "text" out.wav [voice]')
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
