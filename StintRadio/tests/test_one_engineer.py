"""One engineer: his braking calls and his sentences are one voice on one radio, he never says two things at a time, the braking calls can
be silenced on their own, and what he said about a corner is followed up instead of said again."""
import shutil
import time
from types import SimpleNamespace as NS

import pytest

from stintradio import ask
from stintradio import voice as V
from stintradio.advice import Advice
from stintradio.coach import Note
from stintradio.config import LiveSettings, Settings
from stintradio.engineer import Engineer
from stintradio.racewatch import RaceWatch
from stintradio.service import LiveService

CORNER = NS(n=1, brake=1000.0, apex=1100.0, gear=3)


def _pass(cues, free=lambda d: True, epoch=lambda d: 0, corners=(CORNER,), start=0):
    """One lap past the corners at 50 m/s."""
    said = []
    for d in range(start, 1300, 5):
        said += cues.due(float(d), 180.0, 5000.0, corners, free(d), epoch(d))
    return said


# ---- one mouth ------------------------------------------------------------------------------------------------------
def test_a_braking_call_is_skipped_whole_when_he_is_talking():
    cues = V.BrakeCues(4)
    assert _pass(cues, free=lambda d: not 700 <= d <= 850) == []          # talking when it should begin, silent again before "two"
    assert _pass(cues) == ["brake_in_4", "n3", "n2", "n1", "brake", "gear3"]                       # the next lap it is back


def test_talking_before_or_his_own_count_does_not_stop_a_call():
    assert _pass(V.BrakeCues(4), free=lambda d: 750 <= d < 800)[-2:] == ["brake", "gear3"]


def test_a_countdown_never_begins_in_the_middle():
    assert _pass(V.BrakeCues(4), start=900)[0] == "brake_in_2"
    assert _pass(V.BrakeCues(4), start=950)[0] == "brake"
    assert _pass(V.BrakeCues(4), start=830) == ["brake_in_3", "n2", "n1", "brake", "gear3"]         # 3.4 s out: not "four, two, one"


def test_a_countdown_the_driver_cut_off_is_not_taken_up_again():
    assert _pass(V.BrakeCues(4), epoch=lambda d: int(d > 870)) == ["brake_in_4", "n3"]


def test_the_next_corner_waits_for_the_last_ones_count():
    second = NS(n=2, brake=1040.0, apex=1200.0, gear=2)
    cues, sp_hold = V.BrakeCues(4), {"until": -1}

    def free(d):
        return d >= sp_hold["until"]
    said = []
    for d in range(0, 1300, 5):
        out = cues.due(float(d), 180.0, 5000.0, [CORNER, second], free(d), 0)
        if out:
            sp_hold["until"] = d + 80
        said += out
    assert said == ["brake_in_4", "n3", "n2", "n1", "brake", "gear3"]


def test_the_speaker_knows_when_it_is_free_and_lets_a_countdown_finish(tmp_path):
    for n in ("brake_in_2", "n1", "brake", "call"):
        (tmp_path / f"{n}.wav").write_bytes(b"x")
    played, go = [], {"on": True}

    def play(p):
        played.append(p.replace("\\", "/").rsplit("/", 1)[1][:-4])
        while not go["on"]:
            time.sleep(0.005)
    sp = V.Speaker(tmp_path, play=play)
    assert sp.free()
    go["on"] = False
    sp.say_file(tmp_path / "call.wav")
    assert not sp.free()                                            # waiting or talking
    time.sleep(0.1)
    assert played == ["call"] and not sp.free()
    go["on"] = True
    time.sleep(0.1)
    assert sp.free()
    sp.say("brake_in_2")
    time.sleep(0.1)
    sp.say_file(tmp_path / "call.wav", 0, gate=lambda s: True)      # urgent, but he is counting
    time.sleep(0.1)
    assert played[1:] == ["brake_in_2"] and not sp.free()
    sp.say("n1"); time.sleep(0.1)
    sp.say("brake"); time.sleep(0.15)
    assert played[1:] == ["brake_in_2", "n1", "brake", "call"] and sp.free()
    sp.say("brake_in_2")
    sp.interrupt()
    assert sp.hold_until < 0


# ---- one voice ------------------------------------------------------------------------------------------------------
def test_every_take_of_a_cue_is_the_engineers_own_voice():
    from stintradio.radio import KokoroVoice
    v = KokoroVoice("bm_george", 1.1)
    assert {v._styled(*t)["voice"] for t in v.TAKES} == {"bm_george"}


def test_cues_go_through_the_team_radio_once(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not on PATH")
    import subprocess
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=120:d=0.5", str(tmp_path / "n1.wav")], check=True)
    out = V.radio_folder(tmp_path)
    made = (out / "n1.wav").read_bytes()
    assert made and made != (tmp_path / "n1.wav").read_bytes()
    V.radio_folder(tmp_path, run=lambda *a, **k: pytest.fail("made twice"))


# ---- silence just the braking calls -----------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Stop the braking calls.", "Bono, stop the turn by turn braking call outs", "Can you stop telling me when to brake?",
    "no more braking call-outs please", "silence the braking calls", "stop calling the braking points", "stop the countdown",
    "Please stop the turn-by-turn.", "enough with the braking", "turn the braking calls off", "stop counting down", "quiet on the braking",
    "Don't tell me when to brake", "mute the brake calls"])
def test_braking_calls_off(text):
    assert ask.parse_command(text) == "brakes_off"


@pytest.mark.parametrize("text", ["Start the braking calls again", "bring back the braking calls", "braking calls back on",
                                  "turn the braking calls back on", "give me the braking calls back"])
def test_braking_calls_on(text):
    assert ask.parse_command(text) == "brakes_on"


@pytest.mark.parametrize("text,want", [
    ("stop coaching", "coaching_off"), ("stop calling the turns", "turns_off"), ("stop calling the braking boards", "marks_off"),
    ("Why am I braking so early?", None), ("How are my brakes?", None), ("where should I brake for turn three?", None),
    ("should I stop for new brakes?", None), ("is the brake bias right", None), ("can I brake later in turn one", None),
    ("Tell me when the brakes are hot", None), ("don't stop the braking calls", None)])
def test_other_questions_are_not_that_switch(text, want):
    assert ask.parse_command(text) == want


def test_claude_can_switch_it_when_the_words_are_unusual():
    class C:
        messages = NS(create=lambda model, messages: NS(content=[NS(type="text", text=C.raw)]))
    C.raw = '{"reply": "Copy, braking is yours.", "switch": "brakes_off", "build": "a mute"}'
    a = ask.answer("give the brake stuff a miss will you", "", C)
    assert a.command == "brakes_off" and a.build is None
    C.raw = '{"reply": "No.", "switch": "launch"}'
    assert ask.answer("x y", "", C).command is None


def test_switch_silences_only_the_braking_calls_and_is_kept(tmp_path):
    svc = LiveService(str(tmp_path))
    svc.cfg = LiveSettings(corner_guide=0)
    svc.coach, svc.engineer = NS(corners=[CORNER]), Engineer(seed=1)
    spoken = []
    svc.radio = NS(submit=lambda text, cb, failed=None: spoken.append(text))
    svc.speaker = NS(epoch=0, interrupt=lambda: None)

    def lap(n):
        for d in range(0, 1300, 10):
            svc._turn_step(NS(speed=180.0, dist=float(d), lap=n, track_len=5000.0))
    svc._set_brake_calls(False)
    lap(1)
    assert spoken == [] and svc.coaching and Settings.load().live.brake_calls is False
    svc._set_brake_calls(True)
    lap(2)
    assert len(spoken) == 1 and Settings.load().live.brake_calls is True


# ---- what was said is followed up ---------------------------------------------------------------------------------------
def _note(lap, n=4, delta=0.25, brake=-30.0):
    return Note(lap, {4: "corner four", 7: "corner seven"}[n], delta, brake, [], "", n=n)


def _good(lap, n=4):
    return _note(lap, n, 0.0, 0.0)


def _laps(e, laps, hear=True):
    out = []
    for i, notes in enumerate(laps, 1):
        msgs = [m for m in e.lap_done(104.0, 103.0, "leader", None, list(notes)) if m.kind in ("plan", "praise", "line", "habit", "debrief")]
        for m in msgs:
            if hear and m.said:
                m.said()
        out.append(" ".join(m.text for m in msgs))
    return out


def test_a_fixed_corner_is_called_fixed_once_and_never_again():
    said = _laps(Engineer(driver="Alex", plan_mode=True), [[_note(1)]] + [[_good(n)] for n in range(2, 12)])
    assert "turn four" in said[0].lower() and said[1:3] == ["", ""]
    assert "turn four" in said[3].lower() and any(w in said[3] for w in ("sorted", "fixed", "right"))
    assert said[4:] == [""] * 7


def test_a_corner_that_does_not_change_is_said_twice_then_left_alone():
    said = _laps(Engineer(plan_mode=True), [[_note(n)] for n in range(1, 15)])
    heard = [(i, t) for i, t in enumerate(said, 1) if t]
    assert [i for i, _ in heard] == [1, 4]
    assert "still braking early in turn four" in heard[1][1] and "leave that one with you" in heard[1][1]


def test_progress_is_named_with_the_numbers():
    said = _laps(Engineer(plan_mode=True), [[_note(1)], [_note(2, brake=-20.0)], [_note(3, brake=-15.0)], [_note(4, brake=-15.0)]])
    assert said[1:3] == ["", ""] and "Turn four is better, fifteen metres now and it was thirty" in said[3]


def test_a_problem_that_comes_back_is_said_to_be_back():
    laps = [[_note(1)], [_good(2)], [_good(3)], [_good(4)]] + [[_note(n)] for n in range(5, 12)] + [[_good(n)] for n in range(12, 17)]
    said = _laps(Engineer(plan_mode=True), laps + [[_note(n)] for n in range(17, 22)])
    assert said[4:6] == ["", ""] and "Turn four had been fixed but it's slipping again" in said[6]
    assert said[7:] == [""] * 14                                      # once: not a lap-by-lap commentary on the same corner


def test_never_sorted_and_not_sorted_in_one_breath_and_few_things_at_a_time():
    import random
    rng, e = random.Random(4), Engineer(plan_mode=True, seed=4)
    name = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}
    said = _laps(e, [[Note(lap, f"corner {w}", rng.choice([0.0, 0.05, 0.15, 0.3]), rng.choice([-30.0, -5.0, 0.0, 15.0]), [], "", n=n)
                      for n, w in name.items()] for lap in range(1, 41)])
    for t in said:
        assert all(t.lower().count(f"turn {w}") <= 2 for w in name.values()) and not ("slipping" in t and t.count("Turn") > 3)
    per = {w: sum(f"turn {w}" in t.lower() for t in said) for w in name.values()}
    assert max(per.values()) <= 5 and sum(map(bool, said)) <= 16, per          # forty untidy laps


def test_nothing_counts_that_was_not_heard():
    said = _laps(Engineer(plan_mode=True), [[_note(1)], [_note(2)], [_good(3)], [_good(4)], [_good(5)]], hear=False)
    assert said[0] and said[1] and "sorted" not in " ".join(said) and "fixed" not in " ".join(said)


def test_another_corner_still_gets_its_advice():
    said = _laps(Engineer(plan_mode=True), [[_note(1)], [_note(2), _note(2, 7)]])
    assert "turn seven" in said[1].lower() and "turn four" not in said[1].lower()


def test_advice_survives_a_restart_but_not_another_day_car_or_corner_map(tmp_path):
    clock = {"t": 1000.0}
    make = lambda combo="a|b": Advice(tmp_path / "advice.json", combo, now=lambda: clock["t"])
    a = make()
    a.corners([NS(n=4, apex=900.0)])
    a.lap_done([_note(1)])
    a.heard((4, "brake_early", "turn four", 30.0))()
    b = make()
    assert b.lap == 1 and b.may_tell(4, "brake_early") == "" and "turn four, braking early: working on it" in b.facts()
    assert make("a|c").items == {}
    b.corners([NS(n=4, apex=910.0)])
    assert b.items
    b.corners([NS(n=4, apex=1400.0)])
    assert not b.items
    clock["t"] += 4 * 3600
    assert make().items == {}
    (tmp_path / "advice.json").write_text("{broken")
    assert make().items == {}


# ---- race calls ------------------------------------------------------------------------------------------------------
def test_a_rival_who_returns_is_said_to_be_back_and_hovering_is_not_repeated():
    e = Engineer(seed=1)
    call = lambda t, gap: [m.text for m in e.race(t, 5, None, gap, 0.8, None, "Robin Lee") if m.kind == "gap"]
    assert len(call(1000, 0.4)) == 1
    assert call(1030, 0.8) == [] and call(1040, 0.5) == []                      # still there: known
    assert call(1060, 2.5) == [] and call(1090, 0.5) == ["Robin is back on you, within half a second."]


def test_where_the_car_ahead_gains_is_said_twice_at_most():
    e = Engineer(seed=1)
    said = []
    for lap in range(1, 16):
        e._laps = lap
        m = e.battle("Robin Lee", "turn four", 0.2, "turn one", 0.0, 0.3)
        if m:
            m.said()
            said.append(m.text)
    assert len(said) == 2 and said[1].startswith("Still losing it to Robin")


def test_fuel_is_followed_up_and_good_news_is_not_repeated():
    w = RaceWatch()
    w._use, w._times = [2.0, 2.0], [90.0, 90.0]

    def lap(n, fuel):
        w._lap_calls += 1
        me = {"laps": n, "dist": 0.0}
        m = w._fuel_call({"fuel": fuel, "fuel_cap": 60.0, "max_laps": 30, "me": me, "track_len": 5000.0, "end_t": 0, "t": 0}, me)
        return m.text if m else ""
    said = [lap(n, 2.0 * (30 - n) + (0.6 if n < 8 else 2.4)) for n in range(1, 25)]
    texts = [t for t in said if t]
    assert "tight" in texts[0] and texts[1].startswith("Fuel's still marginal") and "You can push again" in texts[-1]
    assert sum("push again" in t for t in texts) == 1 and not any(said[9:])
