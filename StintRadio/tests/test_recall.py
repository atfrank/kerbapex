"""Unprompted calls do not come back within three laps unless something changed: turn numbers, local yellows, the lap plan, where the
car ahead gains. A call counts only once it was heard, and what does come back is worded differently."""
import threading
from types import SimpleNamespace as NS

from stintradio import voice as V
from stintradio.coach import Note
from stintradio.config import LiveSettings
from stintradio.engineer import PLAN_STARTS, Engineer, Msg
from stintradio.racewatch import RaceWatch
from stintradio.recall import Recall
from stintradio.service import LiveService
from stintradio.wording import Wording

LEN = 3000.0


def test_recall():
    r = Recall()
    assert r.due("a", 5)
    heard = r.later(("a", 5, 100.0))
    assert r.due("a", 5, 100.0)                             # made, not heard yet
    heard()
    assert [r.due("a", lap, 100.0) for lap in (5, 6, 7, 8)] == [False, False, False, True]
    assert r.due("a", 6, 200.0, tol=50.0) and not r.due("a", 6, 120.0, tol=50.0)
    assert r.due("a", 1, 100.0) and r.due("b", 5)           # another session, another call


# ---- turn numbers -------------------------------------------------------------------------------------------------
def _svc(tmp_path, monkeypatch, hear=True):
    monkeypatch.setattr(V, "master", lambda p, d: p)
    svc = LiveService(str(tmp_path))
    svc.cfg = LiveSettings(corner_guide=0)
    svc.coach = NS(corners=[NS(n=1, brake=500.0, apex=600.0), NS(n=2, brake=2950.0, apex=40.0)])
    svc.engineer, svc.wording = Engineer(seed=1), Wording(1)
    spoken = []

    def say_file(path, prio, exp, gate, name, heard=None):
        spoken.append(path)
        if hear and heard:
            heard()
    svc.radio = NS(submit=lambda text, cb, failed=None, mood="": cb(text))
    svc.speaker = NS(epoch=0, interrupt=lambda: None, say_file=say_file)
    return svc, spoken


def _lap(svc, spoken, lap):
    del spoken[:]
    for d in range(0, int(LEN), 10):
        svc._turn_step(NS(speed=180.0, dist=float(d), lap=lap, track_len=LEN))
    return list(spoken)


def test_a_turn_is_named_less_and_less_in_other_words(tmp_path, monkeypatch):
    svc, spoken = _svc(tmp_path, monkeypatch)
    laps = [_lap(svc, spoken, n) for n in range(1, 11)]
    assert [len(x) for x in laps] == [2, 0, 0, 2, 0, 0, 0, 0, 0, 2]        # after three laps, then six, then twelve
    said = laps[0] + laps[3]
    assert len(set(said)) == 4 and all("one" in t or "two" in t for t in said)


def test_a_turn_call_that_was_not_heard_is_made_on_the_next_lap(tmp_path, monkeypatch):
    svc, spoken = _svc(tmp_path, monkeypatch, hear=False)
    assert [len(_lap(svc, spoken, n)) for n in (1, 2)] == [2, 2]


def test_a_turn_is_named_again_when_the_corner_map_moved_or_the_driver_asks(tmp_path, monkeypatch):
    svc, spoken = _svc(tmp_path, monkeypatch)
    _lap(svc, spoken, 1)
    svc.coach.corners[0] = NS(n=1, brake=1500.0, apex=1600.0)           # a new reference: turn one is another corner
    assert len(_lap(svc, spoken, 2)) == 1
    from stintradio import ask
    monkeypatch.setattr(ask, "handle", lambda *a, **k: ask.Answer("Copy.", command="turns_on"))
    monkeypatch.setattr("driverdirector.commentary.find_claude_cli", lambda: "claude")
    monkeypatch.setattr("driverdirector.commentary.ClaudeCliClient", lambda *a, **k: None)
    monkeypatch.setattr("driverdirector.tts.cloud_key", lambda *a: "")
    monkeypatch.setattr(V, "play_log", lambda *a: None)
    svc._asked(None)
    assert not svc.error and svc.turn_calls_on and len(_lap(svc, spoken, 3)) == 2


# ---- yellow flags -------------------------------------------------------------------------------------------------
def _yellows(rw, steps, hear=True):
    """(lap, session time, sectors) -> the times a local yellow was called."""
    called = []
    for lap, t, sec in steps:
        out = []
        rw._flags({"phase": 5, "yellow_state": 0, "sector_flags": sec, "t": float(t)}, {"laps": lap, "flag": 0, "penalties": 0}, out)
        for m in out:
            assert m.kind == "flag" and m.priority == 0
            called.append(t)
            if hear:
                m.said()
    return called


GREEN, S1, S2 = [0, 0, 0], [1, 0, 0], [0, 1, 0]


def test_the_same_yellow_is_called_once_in_three_laps():
    steps = [(1, 100, S1), (1, 150, GREEN), (1, 160, S1), (2, 230, GREEN), (2, 260, S1), (3, 330, GREEN), (3, 360, S1),
             (4, 430, GREEN), (4, 460, S1)]
    assert _yellows(RaceWatch(), steps) == [100, 460]


def test_a_new_yellow_is_always_called():
    assert _yellows(RaceWatch(), [(1, 100, S1), (1, 130, GREEN), (1, 160, S2)]) == [100, 160]                   # another sector
    assert _yellows(RaceWatch(), [(1, 100, S1), (1, 130, GREEN), (3, 300, S1)]) == [100, 300]                   # clear for a lap
    assert _yellows(RaceWatch(), [(1, 100, S1), (1, 130, GREEN), (1, 900, S1)]) == [100, 900]                   # sat in the garage
    assert _yellows(RaceWatch(), [(9, 900, S1), (9, 930, GREEN), (0, 10, GREEN), (0, 1000, S1)]) == [900, 1000]  # a new session


def test_a_yellow_nobody_heard_is_called_again():
    assert _yellows(RaceWatch(), [(1, 100, S1), (1, 130, GREEN), (1, 160, S1)], hear=False) == [100, 160]


# ---- the lap plan and the car ahead ---------------------------------------------------------------------------------
def _note(lap, n, delta, **kw):
    name = {4: "corner four", 7: "corner seven"}[n]
    return Note(lap, name, delta, kw.pop("brake_diff", None), [], "", n=n, **kw)


def _plan(e, lap, *notes, hear=True):
    said = [m for m in e.lap_done(104.0 + lap, 103.0, "leader", None, list(notes)) if m.kind == "plan"]
    if hear:
        for m in said:
            m.said()
    return said[0].text if said else ""


def test_the_plan_leaves_out_what_was_just_said():
    e = Engineer(driver="Alex", plan_mode=True)
    four = lambda lap: _note(lap, 4, 0.25, brake_diff=-20.0)
    first = _plan(e, 1, four(1))
    assert first.startswith("Alex, for the upcoming lap, try ") and "turn four" in first
    assert _plan(e, 2, four(2)) == ""                                 # now a habit, but the same advice
    assert [p["n"] for p in e.plan] == [4]                            # still the plan, only not said
    third = _plan(e, 3, four(3), _note(3, 7, 0.2, brake_diff=-20.0))
    assert "turn seven" in third and "turn four" not in third and not third.startswith("Alex, for the upcoming")
    fourth = _plan(e, 4, four(4), _note(4, 7, 0.2, brake_diff=-20.0))
    assert "turn four" in fourth and "turn seven" not in fourth


def test_a_plan_that_was_not_heard_is_said_on_the_next_lap():
    e = Engineer(plan_mode=True)
    assert _plan(e, 1, _note(1, 4, 0.25, brake_diff=-20.0), hear=False) and _plan(e, 2, _note(2, 4, 0.25, brake_diff=-20.0))
    assert len(set(PLAN_STARTS)) == len(PLAN_STARTS)


def test_where_the_car_ahead_gains_is_not_said_again_until_it_changes():
    e = Engineer(seed=1)
    call = lambda lap, where, loss: setattr(e, "_laps", lap) or e.battle("Robin Lee", where, loss, "turn one", 0.0, 0.3)
    call(1, "turn four", 0.2).said()
    assert call(3, "turn four", 0.22) is None
    assert call(3, "turn four", 0.45) and call(3, "turn six", 0.2) and call(4, "turn four", 0.2)


# ---- plumbing -----------------------------------------------------------------------------------------------------
def test_the_speaker_reports_only_what_it_played(tmp_path):
    clip = tmp_path / "x.wav"
    clip.write_bytes(b"")
    done, heard = threading.Event(), []
    sp = V.Speaker(tmp_path, play=lambda p: None)
    sp.say_file(clip, expires=30.0, gate=lambda secs=0: False, heard=lambda: heard.append("dropped"))
    sp.interrupt()
    sp.say_file(clip, heard=lambda: (heard.append("played"), done.set()))
    assert done.wait(5) and heard == ["played"]


def test_the_drivers_name_keeps_the_callback():
    e, f = Engineer(seed=2, driver="Alex"), lambda: None
    assert all(e.address(Msg("Close behind.", kind="gap", said=f)).said is f for _ in range(20))


def test_filler_comes_back_only_after_all_the_others():
    svc, said = LiveService(""), []
    svc._radio = lambda m, gated=True: said.append(m.text)
    n = len(svc.CHECKING)
    for _ in range(2 * n):
        svc._checking()
    assert n >= 10 and len(set(said[:n])) == n and said[:n] == said[n:]
