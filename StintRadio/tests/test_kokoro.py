"""The Kokoro voice: its worker's protocol (with a stand-in worker), the cache, the engine choice and the installer."""
import hashlib
import io
import sys
from types import SimpleNamespace

import pytest

from stintradio import gui_tabs as T
from stintradio import kokoro_setup as K
from stintradio import radio as R
from stintradio import voice as V
from stintradio.config import LiveSettings
from stintradio.service import LiveService

WORKER = '''
import json, sys
print("noise from the model"); print('@@{"ready": true}', flush=True)
for line in sys.stdin:
    j = json.loads(line)
    ok = j["text"] != "bad"
    if ok: open(j["out"], "w", encoding="utf-8").write(f"{j['voice']} {j['speed']} {j['text']}")
    print("@@" + json.dumps({"id": j["id"], "ok": ok, "secs": 0.2, "error": "no phonemes"}), flush=True)
'''


@pytest.fixture
def kokoro(tmp_path, monkeypatch):
    w = tmp_path / "worker.py"
    w.write_text(WORKER, encoding="utf-8")
    monkeypatch.setattr(R.KokoroVoice, "_command", lambda self: ([sys.executable, "-X", "utf8", str(w)], None))
    v = R.KokoroVoice("bf_emma", 1.2)
    yield v
    v.close()


def test_worker_speaks_and_survives_a_bad_sentence(kokoro, tmp_path):
    out = tmp_path / "a.wav"
    kokoro.speak("Box, Zoë.", out)
    assert out.read_text(encoding="utf-8") == "bf_emma 1.2 Box, Zoë." and kokoro.last_secs == 0.2
    pid = kokoro.proc.pid
    with pytest.raises(RuntimeError, match="no phonemes"):
        kokoro.speak("bad", out)
    kokoro.speak("Again.", out)
    assert kokoro.proc.pid == pid


def test_not_installed_is_reported_and_silent(tmp_path, monkeypatch):
    monkeypatch.setattr(K, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(R, "data_dir", lambda: tmp_path)
    r = R.Radio("kokoro", None, chatterbox=R.KokoroVoice())
    assert r.make("Box.") is None and "not installed" in r.errors[0]


def test_clips_are_cached_per_voice_and_speed(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "data_dir", lambda: tmp_path)
    paths = {R.Radio("kokoro", None, chatterbox=R.KokoroVoice(v, s)).path_for("Box.")
             for v, s in (("bm_george", 1.0), ("bm_george", 1.1), ("bm_lewis", 1.0))}
    assert len(paths) == 3


def test_cues_are_made_once(monkeypatch, tmp_path):
    monkeypatch.setattr(V, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(V, "_trim", lambda raw, run, boost, out: out.write_bytes(b"x"))
    said = []
    cb = SimpleNamespace(tag="kokoro_x", speak=lambda text, out, exaggeration: (said.append(text), out.write_bytes(b"r")))
    d = V.make_clips_local(cb)
    n = len(said)
    assert n == len(V.phrases(6)) and "Brake!" in said and V.make_clips_local(cb) == d and len(said) == n


@pytest.mark.parametrize("voice,radio,want", [("kokoro", "", R.KokoroVoice), ("elevenlabs", "kokoro", R.KokoroVoice),
                                              ("kokoro", "elevenlabs", R.KokoroVoice), ("kokoro", "chatterbox", R.ChatterboxVoice),
                                              ("elevenlabs", "", None), ("windows", "", None)])
def test_engine_choice(voice, radio, want):
    svc = LiveService("")
    svc.cfg, svc.commentary_cfg = LiveSettings(voice_engine=voice, radio_engine=radio), None
    got = svc._make_local()
    assert (type(got) if got else None) is want


def test_download_is_kept_only_when_it_is_right(tmp_path, monkeypatch):
    monkeypatch.setattr(K, "root", lambda: tmp_path)
    good = hashlib.sha256(b"model").hexdigest()
    with pytest.raises(OSError, match="did not download"):
        K.fetch("m", 5, good, lambda u, timeout: io.BytesIO(b"wrong"))
    assert list(tmp_path.iterdir()) == []
    assert K.fetch("m", 5, good, lambda u, timeout: io.BytesIO(b"model")).read_bytes() == b"model"


def test_setup_check_names_the_install_command():
    rows = lambda ok: T.setup_checks(True, {"RaceRoom": True}, {"live": {"voice_engine": "kokoro"}}, {}, "ffmpeg", None, None, kokoro=ok)
    assert [r[2] for r in rows(False) if not r[0]] == ["Run: python -m stintradio kokoro install"] and all(r[0] for r in rows(True))
