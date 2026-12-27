"""Natural pacing: the engineer's cached phrases joined with trimmed silence and short pauses instead of butted together."""
import shutil
import subprocess
import wave
from types import SimpleNamespace

import pytest

from stintradio import radio as R


def test_pauses_follow_the_punctuation():
    assert R.pause_after("Bono,") == pytest.approx(0.12)
    assert R.pause_after("Brake later.") == pytest.approx(0.24)
    assert R.pause_after("Box this lap!") == pytest.approx(0.30)
    assert R.pause_after("Copy?") == pytest.approx(0.30)
    assert R.pause_after("Then lift.", last=True) == 0.0


def test_join_filter_trims_fades_and_pads_each_phrase():
    f = R.join_filter([0.12, 0.24, 0.0])
    assert f.count("silenceremove") == 6 and f.count("afade") == 6
    assert "apad=pad_dur=0.12" in f and "apad=pad_dur=0.24" in f and f.count("apad") == 2   # nothing after the last
    assert f.endswith("[p0][p1][p2]concat=n=3:v=0:a=1[a]")


def _radio(tmp_path, monkeypatch, natural, run=subprocess.run):
    import driverdirector.tts as T
    monkeypatch.setattr(R, "radio_dir", lambda: tmp_path)
    monkeypatch.setattr(T, "cloud_key", lambda e: "k")
    asked = []
    r = R.Radio("elevenlabs", SimpleNamespace(elevenlabs_voice_id="v"), run=run, natural=natural,
                post=lambda url, h, body, **k: asked.append(body["text"]) or body["text"].encode())
    return r, asked


def test_a_failed_join_falls_back_to_the_plain_phrases_and_is_not_a_voice_error(tmp_path, monkeypatch):
    def broken(*a, **k):
        raise subprocess.CalledProcessError(1, "ffmpeg")
    r, asked = _radio(tmp_path, monkeypatch, True, run=broken)
    monkeypatch.setattr(R, "_ff", lambda: "ffmpeg")
    assert r._pieces("One forty-three four. Brake later.") == b"One forty-three four.Brake later."
    assert r.pacing_error and r.errors == []
    calls = []
    r.run = lambda *a, **k: calls.append(1)
    r._pieces("One forty-three four. Brake later.")           # not tried again once it failed
    assert calls == [] and asked == ["One forty-three four.", "Brake later."]   # and no phrase paid for twice
    assert not list(tmp_path.glob("phrases/join-*"))


def test_off_or_single_phrase_is_unchanged(tmp_path, monkeypatch):
    calls = []
    r, _ = _radio(tmp_path, monkeypatch, False, run=lambda *a, **k: calls.append(1))
    assert r._pieces("Brake later. Then lift.") == b"Brake later.Then lift."
    r.natural = True
    assert r._pieces("Brake later.") == b"Brake later."
    assert calls == []


def test_paced_clips_have_their_own_cache_name(tmp_path, monkeypatch):
    r, _ = _radio(tmp_path, monkeypatch, True)
    plain, _ = _radio(tmp_path, monkeypatch, False)
    assert r.path_for("Brake later.") != plain.path_for("Brake later.")
    w = R.Radio("windows", None, natural=True), R.Radio("windows", None, natural=False)
    assert w[0].path_for("x") == w[1].path_for("x")          # only ElevenLabs clips are joined


def test_settings_and_service_carry_the_switch():
    from stintradio.config import LiveSettings
    from stintradio.gui import FIELDS
    assert LiveSettings().natural_pacing is True
    assert any(k == "natural_pacing" for _, k, *_ in FIELDS)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not on PATH")
def test_real_join_trims_the_silence_and_adds_the_pause(tmp_path):
    ff = shutil.which("ffmpeg")
    files = []
    for i, freq in enumerate((440, 660)):                       # a 0.5 s tone with 0.4 s of silence either side
        f = tmp_path / f"p{i}.mp3"
        subprocess.run([ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=f={freq}:d=0.5",
                        "-af", "adelay=400,apad=pad_dur=0.4", "-ar", "44100", "-ac", "1", "-b:a", "128k", str(f)],
                       check=True, capture_output=True)
        files.append(f)
    out = R.join_phrases(files, ["Brake later.", "Then lift."], tmp_path / "out.wav")
    with wave.open(str(out)) as w:
        secs = w.getnframes() / w.getframerate()
    assert 1.1 < secs < 1.45                                     # 0.5 + 0.24 + 0.5, not 2.6 with all the silence
