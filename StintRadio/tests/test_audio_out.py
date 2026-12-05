"""The engineer's voice on the driver's chosen output only (never the TV), and picking that output in the panel.
Nothing here plays a sound: the device list and the players are stand-ins."""
from stintradio import voice as V

DEVICES = ["Speakers (Realtek(R) Audio)", "LG TV (NVIDIA High Definition", "Headset Earphone (G325)", "Headset (G325 Hands-Free)"]


def test_pick_output_prefers_an_exact_name_then_the_first_partial_one():
    assert V.pick_output("", DEVICES) is None
    assert V.pick_output("g325", DEVICES) == 2                     # a part of the name, case ignored: the first match
    assert V.pick_output("Headset (G325 Hands-Free)", DEVICES) == 3  # the exact name the panel saves
    assert V.pick_output("AirPods", DEVICES) is None


def test_route_plan_never_falls_back_to_the_default_when_only_is_on():
    assert V.route_plan("", False, None) == "default"
    assert V.route_plan("", True, None) == "default"              # nothing chosen: the Windows default, as before
    assert V.route_plan("G325", False, None) == "default"         # chosen but unplugged: today's fallback stays
    assert V.route_plan("G325", True, None) == "silent"           # chosen, unplugged, only that output: not the TV
    assert V.route_plan("G325", True, 2) == "device"


def test_audio_route_reports_the_choice_and_the_outputs():
    r = V.audio_route("g325", True, DEVICES + [""])
    assert r["route"] == "device" and r["found"] == "Headset Earphone (G325)" and r["only"] is True
    assert r["devices"] == DEVICES                                # empty names are left out
    gone = V.audio_route("G325", True, DEVICES[:2])
    assert gone["route"] == "silent" and gone["found"] == ""


def _patch(monkeypatch, dev, only, played, pcm):
    monkeypatch.setattr(V, "OUTPUT", "G325")
    monkeypatch.setattr(V, "ONLY", only)
    monkeypatch.setattr(V, "output_index", lambda name: dev)
    monkeypatch.setattr(V, "play_log", lambda line: None)
    monkeypatch.setattr(V, "play_pcm", pcm)
    import types
    import sys
    fake = types.SimpleNamespace(PlaySound=lambda *a: played.append(a), SND_FILENAME=1, SND_NODEFAULT=2, SND_PURGE=4,
                                 Beep=lambda *a: played.append(a))
    monkeypatch.setitem(sys.modules, "winsound", fake)


def _wav(tmp_path):
    import wave
    p = tmp_path / "cue.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(b"\0\0" * 80)
    return str(p)


def test_play_with_only_on_and_the_headset_missing_plays_nowhere(tmp_path, monkeypatch):
    played = []
    _patch(monkeypatch, None, True, played, lambda *a: played.append("pcm"))
    V._play_sync(_wav(tmp_path))
    V.tone(880, 60)
    assert played == []                                           # not on the Windows default (the TV), not anywhere


def test_play_with_only_off_and_the_headset_missing_uses_the_default_as_before(tmp_path, monkeypatch):
    played = []
    _patch(monkeypatch, None, False, played, lambda *a: played.append("pcm"))
    V._play_sync(_wav(tmp_path))
    assert len(played) == 1 and played[0] != "pcm"


def test_play_goes_to_the_chosen_output_and_a_failure_stays_off_the_tv_when_only_is_on(tmp_path, monkeypatch):
    played = []
    _patch(monkeypatch, 2, True, played, lambda data, rate, ch, w, dev: played.append(("pcm", dev)))
    V._play_sync(_wav(tmp_path))
    assert played == [("pcm", 2)]

    def broken(*a):
        raise OSError("cannot open sound output 2")
    played.clear()
    _patch(monkeypatch, 2, True, played, broken)
    V._play_sync(_wav(tmp_path))
    assert played == []
    _patch(monkeypatch, 2, False, played, broken)                 # without "only": today's fallback to the default
    V._play_sync(_wav(tmp_path))
    assert len(played) == 1


def test_panel_lists_the_outputs_and_saves_the_choice():
    from stintradio import gui
    from stintradio.config import Settings
    assert gui.device_choices(DEVICES, "") == [gui.DEFAULT_OUT] + DEVICES
    assert gui.device_choices(DEVICES, "G325")[-1] == "G325"     # a saved part-name stays selectable, the form never changes it
    assert gui.device_choices(DEVICES, DEVICES[2]).count(DEVICES[2]) == 1
    base = Settings().model_dump()
    out = gui.merge_form(base, {("live", "audio_out"): DEVICES[2], ("live", "audio_out_only"): True})
    assert out["live"]["audio_out"] == DEVICES[2] and out["live"]["audio_out_only"] is True
    back = gui.merge_form(out, {("live", "audio_out"): gui.DEFAULT_OUT})
    assert back["live"]["audio_out"] == ""                        # the Windows default is saved as blank
    Settings.model_validate(out)
    assert Settings().live.audio_out_only is False                # off by default: nothing changes for anyone today


def test_panel_route_line():
    from stintradio import gui
    assert gui.route_text(None) == ""
    assert gui.route_text({"route": "device", "found": "Headset (G325)", "only": True}) == "heard on Headset (G325) only"
    assert "silent" in gui.route_text({"route": "silent", "audio_out": "G325"})
    assert "Windows default" in gui.route_text({"route": "default", "audio_out": "G325"})
    assert gui.route_text({"route": "default", "audio_out": ""}) == "Windows default output"


def test_audio_outputs_route_plays_nothing_and_reports_the_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(V, "output_devices", lambda: list(DEVICES))
    from fastapi.testclient import TestClient
    from stintradio.config import Settings
    from stintradio.server import create_app
    s = Settings()
    s.live.audio_out, s.live.audio_out_only = "G325", True
    r = TestClient(create_app(s)).get("/api/audio-outputs").json()
    assert r["audio_out"] == "G325" and r["only"] is True
    assert r["route"] in ("device", "default", "silent")         # the device list is Windows-only; the shape is the same
