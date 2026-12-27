import time
from types import SimpleNamespace

from stintradio import overlay_scene as sc
from stintradio import radio as R
from stintradio.service import LiveService


def _radio(tmp_path, monkeypatch):
    import driverdirector.tts as T
    monkeypatch.setattr(R, "radio_dir", lambda: tmp_path)
    monkeypatch.setattr(T, "cloud_key", lambda e: "k")
    calls = []

    def post(*a, **k):
        calls.append(1)
        raise RuntimeError('the voice service answered 401: {"code":"quota_exceeded"}')
    return R.Radio("elevenlabs", SimpleNamespace(elevenlabs_voice_id="v"), post=post), calls


def test_no_credits_reports_failure_and_stops_asking(tmp_path, monkeypatch):
    r, calls = _radio(tmp_path, monkeypatch)
    failed = []
    r.submit("One forty-three four.", lambda p: None, lambda: failed.append(1))
    for _ in range(50):
        if failed:
            break
        time.sleep(0.05)
    assert failed and r.make("Another one.") is None
    assert len(calls) == 1                                  # paused after the refusal


def test_unspoken_call_becomes_a_caption_that_expires():
    svc = LiveService("")
    assert svc.caption() == ""
    svc.unspoken.append((time.monotonic(), "Two tenths off the leader."))
    assert svc.caption() == "Two tenths off the leader." and svc.race_view()["caption"] == "Two tenths off the leader."
    svc.unspoken.append((time.monotonic() - 60, "Old."))
    assert svc.caption() == ""


def test_overlay_draws_the_caption():
    m = sc.Model()
    m.apply({"caption": "Brake later into turn five."}, 0.0)
    assert m.caption == "Brake later into turn five."
    texts = [i[1] for i in sc.dynamic_items(m, 600, 500, "dark") if i[0] == "text"]
    assert "Brake later into turn five." in texts
    m.apply({"caption": ""}, 1.0)
    assert "Brake later into turn five." not in [i[1] for i in sc.dynamic_items(m, 600, 500, "dark") if i[0] == "text"]


def test_phrases_are_paid_for_once_and_shared_between_sentences(tmp_path, monkeypatch):
    import driverdirector.tts as T
    monkeypatch.setattr(R, "radio_dir", lambda: tmp_path)
    monkeypatch.setattr(R, "radio_filter", lambda raw, out, effect, run: out.write_bytes(raw.read_bytes()))
    monkeypatch.setattr(T, "cloud_key", lambda e: "k")
    asked = []
    r = R.Radio("elevenlabs", SimpleNamespace(elevenlabs_voice_id="v"), post=lambda url, h, body, **k: asked.append(body["text"]) or body["text"].encode())
    r.driver = "Bono"
    r.make("One forty-three four. Brake later into turn five.")
    r.make("Bono, brake later into turn five.")                 # the name and "Brake later into turn five." differ: only the name is new
    r.make("One forty-three six. Brake later into turn five.")  # only the lap time is new
    assert asked == ["One forty-three four.", "Brake later into turn five.", "Bono,", "One forty-three six."]
    assert r.pieces_of("Bono, brake later. Then lift.") == ["Bono,", "Brake later.", "Then lift."]
