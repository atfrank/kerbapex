"""Setup changes told on the radio: recognised (and questions and plans left alone), logged with value and lap, compared after three
clean laps with the laps before or the reference, honest about fuel, tyres and scatter, and wired into the live service."""
import json
from types import SimpleNamespace as NS

import pytest

from stintradio import ask, setupchange as SC
from stintradio.engineer import Engineer
from stintradio.laps import Lap
from stintradio.reader import Sample
from stintradio.service import LiveService

CORNERS = [(1, 600.0), (2, 1500.0)]


@pytest.mark.parametrize("text,want", [
    ("I changed my wing to six", ["rear wing to six"]),
    ("I changed my wing to 6.", ["rear wing to six"]),
    ("Okay, I've changed the rear wing from five to six, tell me if it's quicker", ["rear wing to six"]),
    ("I just put the rear wing on 14, can you compare the laps?", ["rear wing to fourteen"]),
    ("We went up two clicks on the wing", ["rear wing up two clicks"]),
    ("I took a click of wing off", ["rear wing down one click"]),
    ("I set the wing to seven and the front anti-roll bar to three", ["rear wing to seven", "front anti-roll bar to three"]),
    ("Changed the wing to six", ["rear wing to six"]),
    ("The rear wing is now six", ["rear wing to six"]),
    ("Rear wing changed to six", ["rear wing to six"]),
    ("I moved the brake bias to fifty-four point five", ["brake bias to fifty-four point five"]),
    ("I changed the tyre pressures to 26.5 psi", ["tyre pressures to twenty-six point five psi"]),
    ("I set the front camber to -3.5", ["front camber to minus three point five"]),
    ("I changed the wing, it's on six now", ["rear wing to six"]),
    ("I changed my rear wing", ["rear wing"]),
    ("I changed to TC 3", ["traction control to three"]),
])
def test_changes_are_understood(text, want):
    assert [c.say() for c in SC.parse(text)] == want


@pytest.mark.parametrize("text", [
    "Should I change my wing to six?", "What if I changed the wing to six?", "Can you change the wing to six?",
    "I will set the wing to six", "I'll put the wing on six", "I want the wing set to six", "I haven't changed the wing",
    "How do I set the wing to six?", "I set the wing to six for the next stop", "Set the wing to six",
    "Set the next stop to forty litres, mediums, all four", "update my setup", "I changed my mind about the wing",
    "How's the wing now?", "I've taken damage to the rear wing", "My tyre pressures are now 27",
    "I dropped two places, the brake balance feels bad", "How much fuel do I have left?",
    "Did you see I changed the wing to six?", "I put it in the wall", "box on lap 32", "",
])
def test_questions_plans_and_other_talk_are_left_alone(text):
    assert SC.parse(text) == []


def _lap(time=100.0, corner=0.0, top=0.0, source="live", sectors=True):
    """2000 m, two corners at 600 and 1500; `corner` and `top` km/h more in the corners and on the straights."""
    s, n = [], 1000
    for i in range(n):
        d = 2.0 * i
        slow = min(abs(d - a) for _, a in CORNERS) < 100
        s.append([d, (90 + corner) if slow else (250 + top), 0, 100, d, 0.0, time * i / n])
    return Lap("Ring", "Car", time, source, s, sectors=[time * 0.3, time * 0.7, time] if sectors else [])


def _snap(pits=False, temp=85.0, fuel=50.0, wet=0.0, sec=()):
    return {"me": {"in_pits": pits, "sec_last": list(sec)}, "car": {"tyre_c": [temp] * 4}, "fuel": fuel, "wetness": wet}


def _drive(log, n, lap=None, worn=(10.0, 11.0), ref=None, pits=False, **snap):
    """Lap `n` (`lap` None: not a clean one) and the first seconds of the next; returns what is said."""
    out = []
    for w in worn:
        out += log.tick(n, _snap(pits, **snap), [w] * 4, CORNERS, ref)
    if lap is not None:
        log.lap_done(n, lap, ref)
    for _ in range(4):
        out += log.tick(n + 1, {"me": {"in_pits": False}}, None, CORNERS, ref)      # nothing measured yet on the next lap
    return out


def test_compared_with_the_laps_before_after_three_clean_laps():
    log = SC.SetupLog()
    for n in (2, 3, 4):
        assert _drive(log, n, _lap(100.0)) == []
    _drive(log, 5, None, pits=True)
    changes, reply = log.heard("I changed my wing to six")            # told on lap six, made in the pits (lap five)
    assert changes[0].lap == 5 and changes[0].told == 6
    assert reply == "Copy, rear wing to six, logged on lap five. Three clean laps and I'll compare."
    assert "0 of 3" in log.view() and "rear wing to six from lap 5" in log.facts()
    said = [_drive(log, n, _lap(99.7, corner=4.0, top=-6.0), temp=88.0, worn=(11.0, 12.5)) for n in (6, 7, 8)]
    assert said[0] == said[1] == []
    said = said[2]
    assert said[0] == "Rear wing to six, three clean laps averaging one thirty-nine seven. That's three tenths quicker than before the change."
    assert said[1] == "Setup check, sector one a tenth quicker, sector two a tenth quicker, sector three a tenth quicker."
    assert "straights down six, minimum corner speeds up four on average, most in turn one, up four" in said[2]
    assert said[3].startswith("Tyres averaging eighty-eight degrees, three hotter, wear one point five percent a lap, it was one point zero.")
    assert said[3].endswith("Quicker, so I'd keep it.")
    assert log.pending is None and _drive(log, 9, _lap(99.7)) == []        # said once
    assert "turn 1 90 to 94" in log.facts()


def test_slow_and_cut_laps_are_not_counted():
    log = SC.SetupLog()
    for n in (2, 3):
        _drive(log, n, _lap(100.0))
    log.heard("I moved the brake bias to 54")                           # counts from the lap it is told on
    assert log.pending["since"] == 4
    _drive(log, 4, _lap(100.0))
    assert _drive(log, 5, _lap(120.0)) == [] and _drive(log, 6, None) == []      # traffic; a cut lap
    _drive(log, 7, _lap(100.3))
    _drive(log, 8, _lap(100.3))
    assert "2 of 3" in log.view()
    assert _drive(log, 9, _lap(100.3))[-1].endswith("Slower, so I'd go back.")


def test_told_late_and_the_reference_when_there_are_no_laps_before():
    log, ref = SC.SetupLog(), _lap(99.0, sectors=False)
    _drive(log, 1, None, ref=ref, pits=True)
    for n in (2, 3, 4):
        _drive(log, n, _lap(100.0), ref=ref)
    _, reply = log.heard("I changed my wing to six")
    assert reply.endswith("Give me a moment and I'll compare.")
    said = log.tick(5, _snap(), [10] * 4, CORNERS, ref)
    assert "one second slower than your reference lap" in said[0]
    assert "sector one three tenths slower" in said[1]                  # the stored lap's time to where our sectors ended
    assert "keep it" not in said[-1] and "go back" not in said[-1]


def test_nothing_to_compare_with_is_said():
    log = SC.SetupLog()
    log.heard("I changed my wing to six")
    for n in (1, 2, 3):
        assert _drive(log, n, _lap(100.0)) == []                         # lap one is a standing start
    said = _drive(log, 4, _lap(100.0))
    assert "nothing from before the change" in said[0] and "quicker" not in " ".join(said)


def test_our_own_new_lap_never_becomes_the_reference():
    log = SC.SetupLog()
    log.heard("I changed my wing to six")
    _drive(log, 2, _lap(100.0))
    _drive(log, 3, _lap(100.0), ref=_lap(100.0))                         # the service's reference is now lap two itself
    assert log.ref is None


@pytest.mark.parametrize("after,why", [(dict(fuel=30.0), "twenty litres less fuel"), (dict(worn=(40.0, 41.0)), "more worn"),
                                       (dict(wet=0.3), "wetter")])
def test_other_differences_take_the_verdict_away(after, why):
    log = SC.SetupLog()
    for n in (2, 3, 4):
        _drive(log, n, _lap(100.0))
    log.heard("I changed the brake bias to 54")
    _drive(log, 5, None, **after)
    said = [x for n in (6, 7, 8) for x in _drive(log, n, _lap(99.0), **after)]
    assert why in said[-1] and "keep it" not in said[-1]


def test_a_second_change_is_compared_together_and_a_repeat_changes_nothing():
    log = SC.SetupLog()
    for n in (2, 3):
        _drive(log, n, _lap(100.0))
    log.heard("I changed the brake bias to 54")
    _drive(log, 4, None)
    _drive(log, 5, _lap(100.0))
    assert "already have" in log.heard("I changed the brake bias to 54")[1] and len(log.log) == 1
    log.heard("I changed the ABS to 3")
    assert log.pending["base"] == 4 and log.pending["since"] == 6
    said = [x for n in (6, 7, 8, 9) for x in _drive(log, n, _lap(100.0))]
    assert said[0].startswith("Brake bias to fifty-four and ABS to three")
    assert log.floor == 6                                               # the next baseline starts after this change


def test_sector_times_that_come_after_the_line_are_taken():
    log = SC.SetupLog()
    log.lap_done(2, _lap(100.0, sectors=False))
    log.tick(3, _snap(sec=(31.0, 69.0, 104.0)), None, CORNERS)          # still the lap before's
    assert log.laps[2].sectors == []
    log.tick(3, _snap(sec=(31.0, 69.0, 100.0)), None, CORNERS)
    assert log.laps[2].sectors == [31.0, 69.0, 100.0]


def test_a_new_session_keeps_the_change_and_a_new_car_does_not():
    log = SC.SetupLog()
    _drive(log, 2, _lap(100.0))
    log.heard("I changed my wing to six")
    log.new_session()
    assert log.pending["since"] == 0 and not log.laps
    log.new_car()
    assert log.pending is None and log.log == []


def test_changing_to_the_other_game_forgets_the_change(tmp_path):
    svc = LiveService(str(tmp_path))
    svc.heard_setup_change("I changed my wing to six")
    svc._fresh()
    assert svc.setup_log.pending is None and svc.setup_log.log == []


def test_answered_without_claude_and_other_questions_pass(tmp_path):
    svc = LiveService(str(tmp_path))
    svc.setup_log.now_lap = 4

    def asked(text):
        d = tmp_path / "clip"
        d.mkdir(exist_ok=True)
        (d / "ask.wav").write_bytes(b"x")
        return ask.handle(d / "ask.wav", svc, "k", None, post=lambda *a: json.dumps({"text": text}).encode())
    assert asked("Hey, I changed my wing to six").reply == (
        "Copy, rear wing to six, logged on lap four. Three clean laps and I'll compare.")
    assert "rear wing to six from lap 4" in ask.facts(svc)
    assert "wing" not in asked("Hey, can you hear me").reply
    assert "pit plan" in asked("Set the next stop to forty litres, mediums").reply
    assert ask.setup_change_answer(NS(), "I changed my wing to six") is None      # a service without the log


def test_the_driver_naming_it_replaces_the_automatic_comparison(tmp_path):
    svc = LiveService(str(tmp_path))
    svc.experiment = NS(name="brake_bias", label="brake bias")
    svc.heard_setup_change("I changed my wing to six")
    assert svc.experiment is not None
    svc.heard_setup_change("I moved the brake bias to 54")
    assert svc.experiment is None


def test_the_live_service_reports_by_itself(tmp_path, monkeypatch):
    svc = LiveService(str(tmp_path))
    monkeypatch.setattr(svc, "_learn", lambda: False)
    svc.engineer, svc.speaker, spoken = Engineer(seed=1), NS(epoch=0), []
    svc.radio = NS(submit=lambda text, cb, failed=None, **k: spoken.append(text))
    svc.coaching = False                                                 # asked for, so also heard with the coaching off
    base = 0.0
    for n in range(1, 10):
        lap = _lap(100.0 if n < 5 else 99.5)
        for i, p in enumerate(lap.samples):
            svc.step(Sample(t=base + p[6], lap=n, lap_start=base, dist=p[0], speed=p[1], throttle=100, brake=0, steer=0, gear=3,
                            rpm=0, x=p[4], z=p[5], delta_best=0, invalid=False, track="Ring", car="Car", track_len=2000.0,
                            last_lap=-1, best_lap=-1))
            if i % 100 == 0:
                svc.snap = {**_snap(), "wear": [0.9] * 4, "session": 1}
                svc._setup_log_step(svc.snap)
        if n == 4:
            assert svc.heard_setup_change("I moved the brake bias to 54").startswith("Copy")
        base += lap.time
    assert svc.error == ""
    assert len([t for t in spoken if t.startswith("Brake bias to fifty-four, three clean laps")]) == 1
    assert "half a second quicker than before the change" in " ".join(spoken)
    svc.snap = None
    assert svc.race_view()["experiment"].startswith("brake bias to fifty-four")
