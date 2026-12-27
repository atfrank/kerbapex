"""Turn numbers on the radio: "Turn one." a few seconds before each corner of the reference lap's corner map, once per
lap (also for a corner just past the line), not in the corner-guide laps or a replay, left to the focus call when it
names the corner, muted with the corner coaching, and switched on and off by radio without touching the coaching."""
from types import SimpleNamespace as NS

from stintradio import ask
from stintradio.config import LiveSettings
from stintradio.engineer import Engineer
from stintradio.service import LiveService

LEN = 3000.0
CORNERS = [NS(n=1, brake=500.0, apex=600.0), NS(n=2, brake=None, apex=1500.0), NS(n=3, brake=2950.0, apex=40.0)]


def _svc(tmp_path, **cfg):
    svc = LiveService(str(tmp_path))
    svc.cfg = LiveSettings(**cfg)
    svc.coach = NS(corners=CORNERS)
    svc.engineer = Engineer(seed=1)
    spoken = []
    svc.radio = NS(submit=lambda text, cb, failed=None: spoken.append(text))
    svc.speaker = NS(epoch=0, interrupt=lambda: None)
    svc._said_focus = set()
    return svc, spoken


def _drive(svc, lap=1, start=0.0, end=LEN, step=10.0, speed=180.0):
    d = start
    while d < end:
        svc._turn_step(NS(speed=speed, dist=d, lap=lap, track_len=LEN))
        d += step


def test_wording_is_fixed_so_the_clip_is_cached():
    m = Engineer.turn_call(1)
    assert m.text == "Turn one." and m.kind == "turn" and m.expires <= 5
    assert Engineer.turn_call(12).text == "Turn twelve."


def test_each_corner_named_once_a_lap_in_time(tmp_path):
    svc, spoken = _svc(tmp_path, corner_guide=0)
    _drive(svc, lap=1)
    assert spoken == ["Turn one.", "Turn two.", "Turn three."]
    _drive(svc, lap=1)                                   # same lap again: nothing new
    assert len(spoken) == 3


def test_said_between_three_and_a_half_and_eight_and_a_half_seconds_out(tmp_path):
    svc, spoken = _svc(tmp_path, corner_guide=0)
    svc._turn_step(NS(speed=180.0, dist=0.0, lap=1, track_len=LEN))       # 500 m at 50 m/s = 10 s: too early
    assert spoken == []
    svc._turn_step(NS(speed=180.0, dist=100.0, lap=1, track_len=LEN))     # 8 s
    assert spoken == ["Turn one."]
    svc2, spoken2 = _svc(tmp_path, corner_guide=0)
    svc2._turn_step(NS(speed=180.0, dist=450.0, lap=1, track_len=LEN))    # 1 s: too late, not said
    assert spoken2 == []


def test_a_corner_across_the_line_is_not_named_twice(tmp_path):
    svc, spoken = _svc(tmp_path, corner_guide=0)
    CORNERS.append(NS(n=4, brake=100.0, apex=200.0))         # its braking point is just after the line
    try:
        svc._turn_step(NS(speed=180.0, dist=2900.0, lap=1, track_len=LEN))   # 300 m to go, on the next lap
        svc._turn_step(NS(speed=180.0, dist=10.0, lap=2, track_len=LEN))     # over the line, still in the window
        assert spoken.count("Turn four.") == 1
    finally:
        CORNERS.pop()


def test_off_by_setting_in_replays_slow_and_in_the_guide_laps(tmp_path):
    svc, spoken = _svc(tmp_path, turn_calls=False, corner_guide=0)
    _drive(svc)
    svc2, spoken2 = _svc(tmp_path, corner_guide=0)
    svc2.replaying = True
    _drive(svc2)
    svc3, spoken3 = _svc(tmp_path, corner_guide=0)
    _drive(svc3, speed=50.0)
    svc4, spoken4 = _svc(tmp_path, corner_guide=3)
    svc4._guide_from = 1                                     # the guide names the corners itself
    _drive(svc4, lap=1)
    svc5, spoken5 = _svc(tmp_path, corner_guide=0)
    svc5.engineer = None                                     # countdown style
    _drive(svc5)
    assert spoken == spoken2 == spoken3 == spoken4 == spoken5 == []


def test_the_focus_call_names_the_focus_corner_instead(tmp_path):
    svc, spoken = _svc(tmp_path, corner_guide=0)
    eng = svc.engineer
    eng.focus, eng.focus_tip, eng.plan_mode = 1, "brake a bit later", False
    eng._tip_lap[1] = eng._laps                              # the focus call has just been made ...
    svc._said_focus.add((1, 1))
    _drive(svc, lap=1)
    assert "Turn one." not in spoken and "Turn two." in spoken
    svc2, spoken2 = _svc(tmp_path, corner_guide=0)           # ... and when it was not made, the turn is still named
    eng2 = svc2.engineer
    eng2.focus, eng2.focus_tip, eng2.plan_mode = 1, "brake a bit later", False
    _drive(svc2, lap=1)
    assert spoken2[0] == "Turn one."


def test_named_with_the_lap_plan_on(tmp_path):
    svc, spoken = _svc(tmp_path, corner_guide=0)
    svc.engineer.plan_mode, svc.engineer.focus, svc.engineer.focus_tip = True, 1, "brake later"
    _drive(svc)
    assert spoken[0] == "Turn one."


def test_muted_with_the_corner_coaching(tmp_path):
    svc, spoken = _svc(tmp_path, corner_guide=0)
    svc.coaching = False
    _drive(svc)
    assert spoken == []


def test_radio_commands_switch_turn_calls_only():
    for t in ("Stop calling the turns", "no more turn numbers please", "turn off the turn calls", "don't call out the corners"):
        assert ask.parse_command(t) == "turns_off", t
    for t in ("Call out the turn numbers", "please call the turns", "turn on the turn numbers", "start calling out the corners"):
        assert ask.parse_command(t) == "turns_on", t
    assert ask.parse_command("stop coaching") == "coaching_off"
    assert ask.parse_command("start coaching again") == "coaching_on"
    assert ask.parse_command("What's the turn number of the hairpin?") is None
    assert ask.parse_command("how was turn three") is None


def test_radio_command_overrides_the_setting_and_keeps_coaching(tmp_path):
    d = tmp_path / "clip"
    d.mkdir()
    wav = d / "ask.wav"
    wav.write_bytes(b"x")
    out = ask.handle(wav, NS(), "k", client=None, post=lambda *a: b'{"text": "Stop calling the turns"}')
    assert out.command == "turns_off" and out.reply == "Copy, no more turn numbers."       # no call to Claude at all

    svc, spoken = _svc(tmp_path, corner_guide=0)
    svc.turn_calls_on = False
    _drive(svc)
    assert spoken == [] and svc.coaching
    svc.turn_calls_on = True
    svc.cfg.turn_calls = False
    _drive(svc, lap=2)
    assert spoken == ["Turn one.", "Turn two.", "Turn three."]
