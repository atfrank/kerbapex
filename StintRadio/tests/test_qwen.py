"""The Qwen voice: made by a server of its own (here a stand-in), checked for rambling, and the calls recorded beforehand."""
import json
import sys
import wave
from types import SimpleNamespace

import pytest

from stintradio import gui_tabs as T
from stintradio import qwen as Q
from stintradio import radio as R
from stintradio import service as S
from stintradio.config import LiveSettings

SERVER = '''
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
log = open(sys.argv[2], "a", encoding="utf-8")
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def answer(self, body, code=200):
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.answer(b"{}")
    def do_POST(self):
        j = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        log.write(json.dumps([self.path, j]) + "\\n"); log.flush()
        if self.path.endswith("voices"): return self.answer(b"{}")
        if j["input"] == "die": import os; os._exit(1)
        if j["input"] == "refuse": return self.answer(b"no", 400)
        ramble = j["input"] == "never" or (j["input"] == "Once." and j["seed"] == 42)
        self.answer(bytes(48000 * (60 if ramble else 1)))
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


@pytest.fixture
def qwen(tmp_path, monkeypatch):
    (tmp_path / "server.py").write_text(SERVER, encoding="utf-8")
    log = tmp_path / "log.txt"
    monkeypatch.setattr(Q, "installed", lambda voice="lively": True)
    monkeypatch.setattr(Q, "reference", lambda voice: (b"wav", "The words."))
    monkeypatch.setattr(Q.QwenVoice, "_command", lambda self, port: [sys.executable, str(tmp_path / "server.py"), str(port), str(log)])
    v = Q.QwenVoice("lively")
    v.sent = lambda: [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    yield v
    v.close()


def test_speaks_in_the_recorded_voice_and_starts_once(qwen, tmp_path):
    out = tmp_path / "a.wav"
    qwen.speak("Box, Zoë.", out)
    pid = qwen.proc.pid
    qwen.speak("Again.", out)
    with wave.open(str(out)) as w:
        assert (w.getframerate(), w.getnframes()) == (24000, 24000)
    (p0, voice), (p1, one), (_, two) = qwen.sent()
    assert p0.endswith("voices") and voice["ref_text"] == "The words." and voice["name"] == one["voice"] == "lively"
    assert one["input"] == "Box, Zoë." and two["input"] == "Again." and qwen.proc.pid == pid


def test_a_rambling_take_is_made_again_and_never_played(qwen, tmp_path):
    out = tmp_path / "a.wav"
    qwen.speak("Once.", out)
    assert len([1 for p, _ in qwen.sent() if p.endswith("speech")]) == 2 and out.is_file()
    out.unlink()
    with pytest.raises(RuntimeError, match="could not say"):
        qwen.speak("never", out)
    assert not out.is_file()


def test_a_server_that_dies_is_started_again(qwen, tmp_path):
    with pytest.raises(RuntimeError, match="stopped"):
        qwen.speak("die", tmp_path / "a.wav")
    assert qwen.proc is None
    qwen.speak("Back.", tmp_path / "a.wav")
    with pytest.raises(RuntimeError, match="refused"):
        qwen.speak("refuse", tmp_path / "a.wav")
    assert qwen.proc.poll() is None
    p = qwen.proc
    qwen.close()
    assert p.wait(5) is not None


def test_not_installed_is_silent_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(Q, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(R, "data_dir", lambda: tmp_path)
    r = R.Radio("qwen", None, chatterbox=Q.QwenVoice())
    assert r.make("Box.") is None and "not installed" in r.errors[0]


def test_one_clip_whatever_the_mood_and_one_per_voice(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "data_dir", lambda: tmp_path)
    a, b = (R.Radio("qwen", None, chatterbox=Q.QwenVoice(v)) for v in ("lively", "calm"))
    assert a.path_for("Up to P3.", "up") == a.path_for("Up to P3.") != b.path_for("Up to P3.")


@pytest.mark.parametrize("voice,radio,want", [("qwen", "", "Qwen"), ("elevenlabs", "qwen", "Qwen"), ("kokoro", "qwen", "Qwen"), ("qwen", "kokoro", "Kokoro")])
def test_engine_choice(voice, radio, want):
    svc = S.LiveService("")
    svc.cfg, svc.commentary_cfg = LiveSettings(voice_engine=voice, radio_engine=radio), None
    assert svc._make_local().name == want


def test_the_calls_recorded_are_the_ones_that_are_said():
    from stintradio.wording import Wording
    said = Q.common("Alex")
    assert len(said) == len(set(said))
    w = Wording(3)
    for t in ("Local yellow ahead, careful.", "Safety car. Full course yellow, keep to the delta.", "Turn four.", "Up to P3.", "Go ahead, Alex.",
              "Five laps to go.", "Last lap. Bring it home."):
        assert all(w.vary(t) in said for _ in range(12)), t
    assert "Alex, local yellow ahead, careful." in said and not [t for t in said if "{" in t or "\\" in t]


def test_setup_check():
    rows = lambda ok: T.setup_checks(True, {"RaceRoom": True}, {"live": {"voice_engine": "qwen"}}, {}, "ffmpeg", None, None, qwen=ok)
    assert ["qwen status" in r[2] for r in rows(False) if not r[0]] == [True] and all(r[0] for r in rows(True))
