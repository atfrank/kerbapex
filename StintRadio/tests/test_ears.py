"""Hands-free listening, following the running game, and the corner note where the reference short-shifts."""
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from stintradio import ask, ears, ptt
from stintradio.config import LiveSettings
from stintradio.service import LiveService
from stintradio.sims import registry


@pytest.mark.parametrize("said,question", [
    ("Hi Bono, how much fuel do I have left?", "how much fuel do I have left?"), ("Hey, Bonno. Stop coaching.", "Stop coaching."),
    ("High Bono what's the gap?", "what's the gap?"), ("Hi Bono.", ""), ("How much fuel?", "How much fuel?")])
def test_the_name_is_not_part_of_the_question(said, question):
    assert ears.strip_wake(said) == question


def test_phrases_use_the_engineers_name():
    assert "hi bono" in ears.phrases("Bono") and "hey engineer" in ears.phrases("") and ears.phrases('A|"b')[0] == "hi ab"


def test_both_ways_to_say_the_name():
    assert ears.sounds("bono") == ["bono", "bonno", "bahno"] and ears.sounds("engineer") == ["engineer"]


@pytest.mark.parametrize("text,name", [("the Bonno what's the gap", True), ("high Bonnell stop coaching", True), ("a bonus lap", False),
                                       ("the bonnet is loose", False), ("I know he is there", False), ("Hi Bob, how are you", False)])
def test_the_name_taken_for_plain_talk(text, name):
    import re
    assert bool(re.match(ears.LIKE["bono"], text, re.I)) is name


def _ears(busy=False):
    got = []
    e = ears.Ears("ffmpeg", lambda: "mic", "Bono", lambda: got.append("wake"), lambda p, named: got.append((p.name, named)),
                  busy=lambda: busy)
    return e, got


def test_events_reach_the_engineer(tmp_path):
    e, got = _ears()
    for line in ("ready", "wake", f"said {tmp_path / 'ask 1.wav'}"):
        e.handle(line)
    time.sleep(0.1)
    e.handle(f"ask {tmp_path / 'ask2.wav'}")
    time.sleep(0.1)
    assert e.ready and got == ["wake", ("ask 1.wav", False), ("ask2.wav", True)]


def test_push_to_talk_wins(tmp_path):
    e, got = _ears(busy=True)
    clip = tmp_path / "ask.wav"
    clip.write_bytes(b"x")
    e.handle("wake")
    e.handle(f"ask {clip}")
    time.sleep(0.05)
    assert got == [] and not clip.exists()


def test_push_to_talk_knows_it_is_recording():
    now = [0.0]
    p = ptt.PushToTalk(None, SimpleNamespace(start=lambda: None, stop=lambda: None), None, clock=lambda: now[0])
    assert not p.recording
    began = p._begin()
    now[0] = 9.0
    assert p.recording
    p._finish(began)
    assert p.recording
    now[0] = 12.0
    assert not p.recording


def test_handsfree_question_can_be_a_command(tmp_path, monkeypatch):
    clip = tmp_path / "c" / "ask.wav"
    clip.parent.mkdir()
    clip.write_bytes(b"x")
    monkeypatch.setattr(ask, "transcribe", lambda *a: "Hi Bono, stop coaching.")
    a = ask.handle(clip, SimpleNamespace(engineer=None, qa=[]), "k", None, wake=True)
    assert a.command == "coaching_off" and not clip.exists()


def test_woken_engineer_answers_by_the_drivers_name():
    svc = LiveService("")
    svc.cfg = LiveSettings(driver_name="Alex", engineer_name="Bono")
    said = []
    svc._radio = lambda m, gated=True: said.append((m.text, gated))
    svc._woken()
    assert said == [("Go ahead, Alex.", False)]


def _sim(name, up=True):
    return type(name, (), dict(id=name, exe=f"{name}.exe", auto_detect=True, available=classmethod(lambda c, cfg=None: up),
                               open=classmethod(lambda c, cfg=None, **o: SimpleNamespace(id=name, close=lambda: None))))


def test_auto_prefers_the_game_that_runs(monkeypatch):
    a, b = _sim("aaa"), _sim("bbb")
    monkeypatch.setattr(registry, "discover", lambda: {"aaa": a, "bbb": b})
    monkeypatch.setattr(registry, "programs", lambda: {"bbb.exe"})
    assert registry.detect() is b
    monkeypatch.setattr(registry, "programs", set)
    assert registry.detect() is a                  # none runs: as before, the first that is there


def test_changes_to_the_other_game_only_when_not_driving(monkeypatch):
    monkeypatch.setattr(registry, "running", lambda cfg=None: _sim("bbb"))
    svc = LiveService("")
    svc.cfg = LiveSettings(game="auto", record=False)
    svc.reader = SimpleNamespace(id="aaa", close=lambda: None)
    svc._follow_game(True, 100.0)
    svc._follow_game(False, 101.0)
    assert svc.reader.id == "aaa"
    svc._follow_game(False, 106.0)
    assert svc.reader.id == "bbb"
    svc.cfg.game, svc.reader = "lmu", SimpleNamespace(id="lmu")
    svc._follow_game(False, 999.0)
    assert svc.reader.id == "lmu"


def test_corner_with_a_short_shift_still_gets_its_note():
    """The list of gear changes used to replace the braking point, and the note was lost to a TypeError."""
    from stintradio import coach as C
    from test_stintradio import _lap
    ref, mine = _lap(500, 60.0), _lap(470, 61.0)
    c = C.Coach(ref, "Test Ring", 2000.0)
    k = next(x for x in c.corners if x.brake is not None)
    c.shifts = [C.Shift(k.apex + 20, 2, 3, 6200, 7400)]
    n = c.judge(mine, k, 2)
    assert n is not None and n.brake_diff is not None and n.short_to == 3 and n.held is False and n.brake_peak


def test_overlay_finds_either_game():
    from stintradio import overlay_native, overlay_window as W
    assert set(W.game_exes("auto")) == {"RRRE64.exe", "Le Mans Ultimate.exe"} and W.game_exes("lmu") == ["Le Mans Ultimate.exe"]
    assert W.game_exes("other.exe") == ["other.exe"] and overlay_native.game_exes is W.game_exes
    win = W.Win.__new__(W.Win)
    shown = {1: ("steam.exe", (0, 0, 900, 900)), 2: ("RRRE64.EXE", (0, 0, 800, 600)), 3: ("RRRE64.exe", (0, 0, 100, 50))}
    win.windows, win.visible, win.pid = lambda: list(shown), lambda h: True, lambda h: h
    win.exe, win.rect = lambda p: shown[p][0], lambda h: shown[h][1]
    assert win.game_window(W.game_exes("auto")) == (2, (0, 0, 800, 600))
    assert win.game_window(W.game_exes("lmu")) == (None, None)


def test_engineer_checks_in_once_and_asks_for_a_lap_without_a_reference():
    svc = LiveService("")
    svc.cfg = LiveSettings()
    svc.engineer = SimpleNamespace(driver="Alex")
    said = []
    svc._radio = lambda m, gated=True: said.append(m.text)
    svc._check_in = 10.0
    for t in (11.0, 13.5, 14.0):
        svc._check_in_step(SimpleNamespace(t=t))
    assert len(said) == 1 and said[0].startswith("I'm with you, Alex. No lap")
