"""The grid and the first lap: no yellows for the getaway, no gaps in a pack, no lap time from a standing start."""
import pytest

from stintradio import briefing as BR
from stintradio.engineer import Engineer
from stintradio.racestart import AWAY, GRID, LAP_ONE, RaceStart
from stintradio.racewatch import RaceWatch
from stintradio.wording import Wording

from test_stintradio import _snap


def _info(phase, laps=0, kind=2):
    return {"type": kind, "phase": phase, "laps": laps}


def test_grid_then_away_then_lap_one_then_the_race():
    r = RaceStart()
    assert r.update(_info(4), 100.0, 18) == GRID and r.grid_place == 18
    assert [r.update(_info(5), t, 15) for t in (110.0, 139.0, 141.0, 259.0, 261.0)] == [AWAY, AWAY, LAP_ONE, LAP_ONE, ""]
    assert not r.lap_one_done
    assert r.update(_info(5, laps=1), 262.0) == "" and r.grid_place == 18 and r.lap_one_done
    r.update(_info(5, laps=1), 263.0)
    assert not r.lap_one_done                                                              # once
    assert r.update(_info(4), 300.0, 3) == GRID and r.grid_place == 3                      # the race was started again


@pytest.mark.parametrize("info", [None, {}, _info(4, kind=0), _info(5, kind=1), _info(-1), _info(5, laps=3)])
def test_other_sessions_and_a_race_joined_later_are_as_always(info):
    r = RaceStart()
    assert r.update(info, 5.0) == "" and not r.lap_one_done


def _kinds(rw, **kw):
    return [m.kind for m in rw.update(_snap(**kw))]


def test_yellow_of_the_getaway_is_not_called_but_one_still_out_afterwards_is():
    rw = RaceWatch()
    for k, st in enumerate((GRID, AWAY, AWAY)):
        assert "flag" not in _kinds(rw, t=float(k), start=st, speed=90.0, sector_flags=[1, 0, 0], me={"flag": 6})
    assert "flag" in _kinds(rw, t=31.0, start=LAP_ONE, speed=150.0, sector_flags=[1, 0, 0])
    rw = RaceWatch()
    _kinds(rw, t=0.0, start=AWAY, speed=90.0, sector_flags=[1, 0, 0])
    assert "flag" not in _kinds(rw, t=31.0, start=LAP_ONE, speed=150.0)


def test_a_safety_car_and_a_penalty_are_always_called():
    rw = RaceWatch()
    rw.update(_snap(start=GRID, speed=0.0))
    assert _kinds(rw, t=5.0, start=AWAY, speed=90.0, phase=6, me={"penalties": 1}) == ["flag", "penalty"]


def test_no_yellow_for_the_car_that_stands_there():
    rw = RaceWatch()
    assert "flag" not in _kinds(rw, t=0.0, speed=5.0, sector_flags=[0, 1, 0])
    assert "flag" not in _kinds(rw, t=9.0, speed=120.0, sector_flags=[0, 1, 0])            # our own, still out behind us
    rw = RaceWatch()
    assert "flag" not in _kinds(rw, t=0.0, speed=0.0, sector_flags=[0, 1, 0], me={"in_pits": True})
    assert "flag" in _kinds(rw, t=9.0, speed=120.0, sector_flags=[0, 1, 0])                # somebody else's


def test_the_length_of_the_race_is_not_time_to_go():
    rw = RaceWatch()
    assert "progress" not in _kinds(rw, t=5.0, end_t=900.0, max_laps=1_000_000)
    assert "progress" in _kinds(rw, t=305.0, end_t=900.0, max_laps=1_000_000)              # ten to go
    assert "progress" not in _kinds(RaceWatch(), max_laps=10)
    assert "progress" in _kinds(RaceWatch(), max_laps=10, me={"laps": 5}, lap=6)


def test_lap_one_says_where_it_left_us():
    e = Engineer(seed=1)
    assert e.lap_one(100.0, 15, 18).text == "Lap one done. You're P15, up three."
    assert e.lap_one(100.0, 19, 18).text == "Lap one done. You're P19, down one."
    assert e.lap_one(100.0, 18, 18).text == "Lap one done. You're P18, where you started."
    assert e.lap_one(100.0, 18, None).text == "Lap one done. You're P18."


def test_the_race_briefing_is_short_and_says_the_grid_place():
    ptrs = [{"key": 1, "name": "turn one", "habit": "wide", "loss": 0.3}]
    for seed in range(12):
        m = BR.briefing("race", 90.0, None, ptrs, 9, {"laps": 0, "minutes": 15}, book=Wording(seed), place=18)
        assert "ifteen minutes" in m.text and "P18" in m.text and "turn one," not in m.text and "ninety" not in m.text
        assert len(m.text.split()) <= 30 and m.expires <= 10


def test_nothing_in_the_service_hides_one_of_its_own_commands():
    from stintradio.service import LiveService
    svc = LiveService("")
    assert [n for n in vars(svc) if callable(getattr(LiveService, n, None))] == [] and callable(svc.start)
