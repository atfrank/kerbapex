"""Where to brake, by what the driver can see: the distance board worked out from the reference lap, landmarks named by voice and
kept per track, and the call before the corner."""
import math
import time
from types import SimpleNamespace as NS

import pytest

from stintradio import ask
from stintradio import landmarks as LM
from stintradio.coach import Coach
from stintradio.config import LiveSettings
from stintradio.engineer import Engineer
from stintradio.laps import Lap
from stintradio.service import LiveService
from stintradio.wording import Wording

LEN = 3000.0


def lap(brake=910.0, turn=1000.0, positions=True, bend=0.0):
    """A straight, a 60 m radius right-angle corner from `turn` on, a straight; braking from `brake`. `bend`: the approach
    curves this many degrees a metre."""
    s, x, z, h, t = [], 0.0, 0.0, 0.0, 0.0
    for i in range(1500):
        d = i * 2.0
        if turn <= d < turn + 94:
            h += 2.0 / 60.0
        elif d < turn:
            h += math.radians(bend) * 2.0
        x, z = x + 2.0 * math.cos(h), z + 2.0 * math.sin(h)
        v = 220.0 if d < brake else max(80.0, 220.0 - (d - brake) * 1.1) if d < turn + 50 else min(220.0, 80.0 + (d - turn - 50) * 0.3)
        s.append([d, v, 80.0 if brake <= d < turn + 20 else 0.0, 0.0 if brake <= d < turn + 50 else 100.0,
                  x if positions else None, z if positions else None, t, 3, 6000])
        t += 2.0 / (v / 3.6)
    return Lap("Test Ring", "Car", t, "live", s)


def corner(n=1, brake=910.0, apex=1050.0, turn_in=1000.0):
    return NS(n=n, brake=brake, apex=apex, turn_in=turn_in, look="", gear=3, brake_peak=80.0, throttle_at=None)


def service(tmp_path, *corners, **cfg):
    svc = LiveService(str(tmp_path))
    svc.cfg = LiveSettings(corner_guide=0, **cfg)
    svc.coach = NS(corners=list(corners), rt=None)
    svc.engineer = Engineer(seed=1)
    spoken = []
    svc.radio = NS(submit=lambda text, cb, failed=None: spoken.append(text))
    svc.speaker = NS(epoch=0, interrupt=lambda: None)
    svc.sample = at(0.0)
    return svc, spoken


def at(d, speed=180.0, n=1):
    return NS(speed=speed, dist=d, lap=n, track_len=LEN, track="Test Ring", car="Car", brake=0.0)


def drive(svc, start=0.0, end=LEN, n=1):
    for i in range(int((end - start) / 10)):
        svc.sample = at(start + i * 10.0, n=n)
        svc._turn_step(svc.sample)


# ---- the board -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("metres, said", [
    (90, "just after the hundred board"), (100, "at the hundred board"), (104, "at the hundred board"), (115, "just before the hundred board"),
    (140, "just after the one fifty board"), (190, "just after the two hundred board"), (310, "just before the three hundred board"),
    (250, ""), (20, ""), (400, ""), (None, "")])
def test_the_nearest_board_or_none(metres, said):
    assert LM.board_phrase(metres) == said


def test_the_turn_in_comes_from_the_reference_laps_positions():
    t0 = time.perf_counter()
    c = Coach(lap(), "Test Ring", LEN).corners[0]
    assert time.perf_counter() - t0 < 1.0                                  # made while driving: must stay quick
    assert c.brake == 910.0 and 995 <= c.turn_in <= 1012
    assert LM.phrase(None, "Test Ring", c) == "just after the hundred board"


def test_no_board_without_positions_or_on_a_curved_approach():
    for ref in (lap(positions=False), lap(bend=0.2)):
        c = Coach(ref, "Test Ring", LEN).corners[0]
        assert c.brake is not None and c.turn_in is None and LM.phrase(None, "Test Ring", c) == ""


# ---- what the driver says --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, n, rel, name", [
    ("Turn three, brake at the marshal post.", 3, "at", "marshal post"),
    ("For turn 3 I brake just before the bridge", 3, "just before", "bridge"),
    ("Brake at the bridge for turn twelve", 12, "at", "bridge"),
    ("The landmark for turn four is the kerb start.", 4, "at", "kerb start"),
    ("Hey Bono, my braking point at turn one is right after the tyre wall", 1, "just after", "tyre wall"),
    ("Can you use the marshal post for turn two, please?", 2, "at", "marshal post"),
    ("Use the bridge as my braking marker for turn twenty-one", 21, "at", "bridge"),
    ("Turn one landmark is the white sign", 1, "at", "white sign"),
    ("turn five brake at the 150 metre board", 5, "at", "150 board")])
def test_landmarks_are_understood(text, n, rel, name):
    assert LM.parse(text) == dict(do="name", n=n, rel=rel, name=name)


def test_no_boards_and_forget():
    for t in ("There are no boards at turn three", "There's no 100 board at turn 3", "Turn three doesn't have a board"):
        assert LM.parse(t) == dict(do="no_board", n=3), t
    for t in ("Forget the landmark at turn three", "remove the marker for turn 3", "Forget the bridge at turn three"):
        assert LM.parse(t) == dict(do="forget", n=3), t


@pytest.mark.parametrize("text", [
    "Where do I brake for turn three?", "Should I brake at the bridge for turn three?", "How was turn three?", "brake at the bridge",
    "Turn three, I brake too late", "Use third gear for turn three", "Don't brake at the bridge for turn three",
    "Turn three, brake after that", "Set the next stop to forty litres, mediums, all four", "Turn three felt good", ""])
def test_everything_else_is_left_to_the_others(text):
    assert LM.parse(text) is None


# ---- kept, and used in place of the board ----------------------------------------------------------------------------
def test_named_kept_per_track_and_forgotten(tmp_path):
    svc, _ = service(tmp_path, corner(3))

    def say(q):
        return ask.landmark_answer(svc, q)
    assert say("Turn three, brake at the marshal post") == "Copy, turn three, brake at the marshal post."
    again = LM.Landmarks()                                                 # a restart: read from the file
    assert LM.phrase(again, "Test Ring", corner(5)) == "at the marshal post"      # by the place on the lap, whatever its number is now
    assert LM.phrase(again, "Other Ring", corner(3)) == "just after the hundred board"
    assert say("There are no boards at turn three") == "Copy, no boards at turn three."
    assert LM.phrase(svc.landmarks, "Test Ring", corner(3)) == ""
    assert say("Forget the landmark at turn three") == "Copy, landmark for turn three forgotten."
    assert LM.phrase(LM.Landmarks(), "Test Ring", corner(3)) == "just after the hundred board"
    assert say("Forget the landmark at turn three") == "I have no landmark for turn three."


def test_it_says_when_it_cannot_place_the_corner(tmp_path):
    svc, _ = service(tmp_path, corner(1), corner(2, brake=None, apex=2000.0))
    assert "don't have a turn nine" in ask.landmark_answer(svc, "Turn nine, brake at the bridge")
    assert "doesn't brake for turn two" in ask.landmark_answer(svc, "Turn two, brake at the bridge")
    svc.coach = None
    assert "need a reference lap" in ask.landmark_answer(svc, "Turn one, brake at the bridge")
    assert not svc.landmarks.tracks and ask.landmark_answer(svc, "How is my fuel?") is None


def test_a_reference_that_brakes_elsewhere_does_not_get_a_wrong_landmark(tmp_path):
    marks = LM.Landmarks(tmp_path / "l.json")
    marks.put("Test Ring", corner(), "at", "bridge")

    def where(b):
        return LM.phrase(marks, "Test Ring", corner(brake=b))
    assert where(915.0) == "at the bridge" and where(935.0) == "just after the bridge" and where(885.0) == "just before the bridge"
    assert where(810.0) == "just after the two hundred board"              # 100 m earlier: another car, the bridge is no use


def test_an_unreadable_file_is_kept_aside(tmp_path):
    p = tmp_path / "landmarks.json"
    p.write_text("not json", encoding="utf-8")
    assert not LM.Landmarks(p).tracks and (tmp_path / "landmarks.bad.json").read_text(encoding="utf-8") == "not json"


# ---- the call --------------------------------------------------------------------------------------------------------
def test_called_with_the_turn_number_once_a_lap(tmp_path):
    svc, spoken = service(tmp_path, corner(1), corner(2, brake=2000.0, apex=2100.0, turn_in=None))
    drive(svc)
    assert spoken == ["Turn one, brake just after the hundred board.", "Turn two."]      # nothing known for two: the number alone
    ask.landmark_answer(svc, "Turn two, brake at the bridge")
    drive(svc, n=2)
    assert spoken[2:] == ["Turn one, brake just after the hundred board.", "Turn two, brake at the bridge."]


def test_waits_for_the_straight_then_says_the_number_alone(tmp_path):
    svc, spoken = service(tmp_path, corner(2, apex=600.0, brake=500.0), corner(3, brake=1050.0, apex=1150.0, turn_in=1140.0))
    drive(svc, start=640.0, end=700.0)                      # turn three is in range, but turn two's exit is not over yet
    assert spoken == []
    drive(svc, start=700.0, end=720.0)
    assert spoken == ["Turn three, brake just after the hundred board."]
    late, said = service(tmp_path, corner(1))
    drive(late, start=640.0, end=905.0)                     # 5.4 s to the braking point: no time for the long call
    assert said == ["Turn one."]


def test_off_by_setting_and_by_radio(tmp_path):
    svc, spoken = service(tmp_path, corner(1), brake_marks=False)
    drive(svc)
    svc.brake_marks_on = True
    drive(svc, n=2)
    assert spoken == ["Turn one.", "Turn one, brake just after the hundred board."]
    for t in ("Stop calling the braking boards", "no more boards please", "turn off the landmarks"):
        assert ask.parse_command(t) == "marks_off", t
    for t in ("Call the braking boards", "turn on the landmarks", "start calling the boards"):
        assert ask.parse_command(t) == "marks_on", t
    for t in ("There are no boards at turn three", "turn off the board at turn three", "what are my braking points"):
        assert ask.parse_command(t) is None, t


def test_a_fault_leaves_the_turn_number(tmp_path):
    svc, spoken = service(tmp_path, corner(1))
    svc.landmarks = NS(get=lambda *a: 1 / 0)
    drive(svc)
    assert spoken == ["Turn one."]


def test_worded_differently_with_the_same_facts():
    w = Wording(1)
    said = {w.vary("Turn one, brake just after the hundred board.") for _ in range(8)}
    assert len(said) == 4 and all("urn one" in s and "just after the hundred board" in s for s in said)
    assert {w.vary("Turn three, fast right.") for _ in range(8)} == {"Turn three, fast right."}      # not "fast right next"


def test_answered_without_claude_and_in_the_facts(tmp_path):
    svc, _ = service(tmp_path, corner(1))
    d = tmp_path / "clip"
    d.mkdir()
    (d / "ask.wav").write_bytes(b"x")
    out = ask.handle(d / "ask.wav", svc, "k", client=None, post=lambda *a: b'{"text": "Turn one, brake at the bridge."}')
    assert out.reply == "Copy, turn one, brake at the bridge." and out.command is None
    assert "turn 1 at the bridge (named by the driver)" in LM.facts(svc)
    svc.landmarks.forget("Test Ring", 1050.0)
    assert "turn 1 just after the hundred board (estimated)" in LM.facts(svc)
