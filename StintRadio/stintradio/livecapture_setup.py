"""KerbApex's own OBS: a copy of the OBS Studio installed on this PC, with its own settings, scene and control port.

The copy runs in OBS's portable mode, so the OBS you use yourself (its scenes, profiles, accounts) is never opened or changed, and its
program has another name (kerbapex_obs.exe), so nothing that looks for "obs64.exe" ever closes this one or takes it for yours.
Nothing is downloaded. The files OBS reads at its start are written here; the scene itself is built over OBS's websocket (livecapture.py).
"""
from __future__ import annotations

import json
import secrets
import shutil
from pathlib import Path
from typing import Optional

from .config import RecordingSettings, data_dir

EXE = "kerbapex_obs.exe"
NAME = "KerbApex"                      # the profile, the scene collection
SCENE = "Race"
PORT = 4466                            # OBS's own default is 4455: yours keeps that one
ENCODERS = {"hevc": "h265_texture_amf", "av1": "av1_texture_amf", "h264": "h264_texture_amf"}
TRACKS = ("Everything", "Game", "Microphone", "Engineer")
SKIP = shutil.ignore_patterns("logi_obs_plugin*", "uninstall.exe", "*.pdb")        # other makers' add-ons stay out


def home() -> Path:
    return data_dir() / "livecapture"


def obs_dir() -> Path:
    return home() / "obs"


def exe_path(root: Optional[Path] = None) -> Path:
    return (root or obs_dir()) / "bin" / "64bit" / EXE


def installed_obs() -> Optional[Path]:
    """The folder of the OBS Studio installed on this PC."""
    try:
        from driverdirector.launcher import find_obs
    except ImportError:
        return None
    exe = find_obs()
    return Path(exe).resolve().parents[2] if exe else None


def stamp(source: Path) -> str:
    """Which build of OBS a folder holds: size and time of its program."""
    st = (source / "bin" / "64bit" / "obs64.exe").stat()
    return f"{st.st_size}-{int(st.st_mtime)}"


def is_ready(root: Optional[Path] = None) -> bool:
    return exe_path(root).is_file() and ((root or obs_dir()) / "copied_from.txt").is_file()


def is_current(source: Optional[Path], root: Optional[Path] = None) -> bool:
    """The copy is there and is the same OBS as the installed one (which may have been updated since)."""
    try:
        return is_ready(root) and (source is None or ((root or obs_dir()) / "copied_from.txt").read_text(encoding="utf-8") == stamp(source))
    except OSError:
        return False


def copy_obs(source: Path, root: Optional[Path] = None) -> Path:
    """Copy (or renew) the program files. The settings folder of the copy is kept. The mark that says it is complete is written last."""
    root = root or obs_dir()
    mark = root / "copied_from.txt"
    mark.unlink(missing_ok=True)
    for part in ("bin", "core", "data", "obs-plugins"):
        shutil.rmtree(root / part, ignore_errors=True)
        if (source / part).is_dir():
            shutil.copytree(source / part, root / part, ignore=SKIP)
    (root / "bin" / "64bit" / "obs64.exe").replace(exe_path(root))
    mark.write_text(stamp(source), encoding="utf-8")
    return root


# ---- the files OBS reads when it starts ------------------------------------------------------------------------------

SIZES = {"4k": (3840, 2160), "1440p": (2560, 1440)}
FAST_FROM = 3440 * 1440 * 60 * 1.05     # pixels a second the card's slower preset can surely keep up with


def even(n: float) -> int:
    n = int(n + 0.001)
    return n - n % 4                                 # OBS makes the picture's width a multiple of 4, and would scale it to get there


def picture(cfg: RecordingSettings, w: int, h: int) -> tuple:
    """The recording's width and height for a game window of this size: enlarged as asked, never made smaller, the shape kept."""
    tw, th = SIZES.get(cfg.size, (0, 0))
    k = max(1.0, min(tw / w, th / h))
    return even(w * k), even(h * k)


def auto_bitrate(w: int, h: int, fps: int) -> int:
    """Mbit/s from which more is not visibly better, measured on race footage (RX 9070 XT, HEVC): about 120 for 1920x1080 at 60, 200 for 4K."""
    return max(20, int(round(120 * (w * h / (1920 * 1080)) ** 0.37 * fps / 60 / 5) * 5))


def bitrate(cfg: RecordingSettings, w: int, h: int) -> int:
    """For a picture (not a window) of this size."""
    return cfg.bitrate_mbps or auto_bitrate(w, h, cfg.fps)


def encoder_settings(cfg: RecordingSettings, w: int, h: int) -> dict:
    preset = "quality" if w * h * cfg.fps <= FAST_FROM else "balanced"       # in 4K "quality" makes 77 frames a second, too close to 60
    return {"rate_control": "VBR", "bitrate": bitrate(cfg, w, h) * 1000, "preset": preset, "keyint_sec": 2}


def ini(sections: dict) -> str:
    return "\n".join(f"[{name}]\n" + "".join(f"{k}={v}\n" for k, v in keys.items()) for name, keys in sections.items())


def profile(cfg: RecordingSettings, w: int, h: int, folder: str) -> dict:
    """The profile's basic.ini. Hybrid MP4: a file that still plays when OBS or the PC stops in the middle."""
    folder = folder.replace("\\", "/")
    return {
        "General": {"Name": NAME},
        "Output": {"Mode": "Advanced", "FilenameFormatting": "%CCYY.%MM.%DD-%hh.%mm", "Reconnect": "false"},
        "AdvOut": {"RecType": "Standard", "RecFilePath": folder, "RecFormat2": "hybrid_mp4", "RecTracks": (1 << len(TRACKS)) - 1,
                   "RecEncoder": ENCODERS[cfg.encoder], "RecAudioEncoder": "ffmpeg_aac", "RecUseRescale": "false", "RecRB": "false",
                   "RecSplitFile": "false", **{f"Track{i}Name": n for i, n in enumerate(TRACKS, 1)},
                   **{f"Track{i}Bitrate": 192 for i in range(1, len(TRACKS) + 1)}},
        "Video": {"BaseCX": w, "BaseCY": h, "OutputCX": w, "OutputCY": h, "FPSType": 1, "FPSInt": cfg.fps, "FPSCommon": cfg.fps,
                  "ColorFormat": "NV12", "ColorSpace": "709", "ColorRange": "Partial"},
        "Audio": {"SampleRate": 48000, "ChannelSetup": "Stereo"},
    }


def program_settings() -> dict:
    """user.ini / global.ini: no first-start wizard, no update check, no window, below-normal priority."""
    return {
        "General": {"FirstRun": "true", "EnableAutoUpdates": "false", "ConfirmOnExit": "false", "ProcessPriority": "BelowNormal",
                    "Pre19Defaults": "false", "Pre21Defaults": "false", "Pre23Defaults": "false", "Pre24.1Defaults": "false"},
        "Basic": {"Profile": NAME, "ProfileDir": NAME, "SceneCollection": NAME, "SceneCollectionFile": NAME + ".json", "ConfigOnNewProfile": "false"},
        "BasicWindow": {"PreviewEnabled": "false", "SysTrayEnabled": "true", "SysTrayWhenStarted": "true", "SysTrayMinimizeToTray": "true"},
    }


def scene_collection() -> dict:
    """An empty scene and, on purpose, no global sound devices: a first start of OBS would otherwise add the default microphone by itself."""
    scene = {"name": SCENE, "id": "scene", "versioned_id": "scene", "settings": {"id_counter": 0, "custom_size": False, "items": []},
             "mixers": 0, "enabled": True, "muted": False, "volume": 1.0}
    return {"name": NAME, "current_scene": SCENE, "current_program_scene": SCENE, "scene_order": [{"name": SCENE}], "sources": [scene],
            "groups": [], "transitions": [], "quick_transitions": [], "saved_projectors": [], "current_transition": "Cut", "transition_duration": 0}


def write_config(cfg: RecordingSettings, w: int, h: int, folder: str, root: Optional[Path] = None) -> str:
    """Write everything OBS reads at its start. Returns the password of its control port, a new one every time."""
    base = (root or obs_dir()) / "config" / "obs-studio"
    prof, scenes, ws = base / "basic" / "profiles" / NAME, base / "basic" / "scenes", base / "plugin_config" / "obs-websocket"
    for d in (prof, scenes, ws):
        d.mkdir(parents=True, exist_ok=True)
    text = ini(program_settings())
    (base / "user.ini").write_text(text, encoding="utf-8")
    (base / "global.ini").write_text(text, encoding="utf-8")
    (prof / "basic.ini").write_text(ini(profile(cfg, w, h, folder)), encoding="utf-8")
    (prof / "recordEncoder.json").write_text(json.dumps(encoder_settings(cfg, w, h)), encoding="utf-8")
    (scenes / f"{NAME}.json").write_text(json.dumps(scene_collection()), encoding="utf-8")       # built anew each time: nothing old lingers
    password = secrets.token_urlsafe(18)
    (ws / "config.json").write_text(json.dumps({"alerts_enabled": False, "auth_required": True, "first_load": False, "server_enabled": True,
                                                "server_password": password, "server_port": PORT}), encoding="utf-8")
    return password


def saved_password(root: Optional[Path] = None) -> str:
    """The password the running copy was started with."""
    try:
        p = (root or obs_dir()) / "config" / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"
        return json.loads(p.read_text(encoding="utf-8")).get("server_password", "")
    except (OSError, ValueError):
        return ""


def start_command(root: Optional[Path] = None) -> list:
    return [str(exe_path(root)), "--portable", "--multi", "--minimize-to-tray", "--disable-updater", "--disable-missing-files-check",
            "--websocket_ipv4_only", "--profile", NAME, "--collection", NAME, "--scene", SCENE]
