""""Tell me when the tyres are up to temperature": one call, in the window or at a named temperature (made-up snapshots)."""
import pytest

from stintradio import ask, jobs
from stintradio.racewatch import RaceWatch

ME = {"id": 1, "place": 3, "cls": "GT3", "me": True, "dist": 1000.0, "in_pits": False, "laps": 0, "penalties": 0,
      "finish": 0, "pit_state": 0, "flag": 0}
BAND = [(70.0, 100.0)] * 4                                   # the game's own window, as RaceRoom gives it


def snap(temps, t=0.0, in_pits=False, lmu=False, **kw):
    me = dict(ME, in_pits=in_pits)
    s = {"session": 0, "t": t, "end_t": 0.0, "max_laps": 10, "phase": 5, "yellow_state": 0, "sector_flags": [0, 0, 0],
         "raining": 0.0, "wetness": 0.0, "track_len": 5000.0, "me": me, "cars": [me], "fuel": 50.0, "fuel_cap": 90.0,
         "wear": [1.0] * 4, "impact_t": 0.0, "impact_mag": 0.0, "lap": 1, "tyre": "Medium"}
    s.update({"car": {"tyre_c": temps}} if lmu else {"tyre_tread_c": temps, "tyre_band_c": BAND})
    return dict(s, **kw)


def book(cond="tyres_in_window", lmu=False, **kw):
    b = jobs.JobBook()
    job = jobs.parse({"when": "when", "cond": cond, **kw}, snap([40.0] * 4, lmu=lmu))
    assert job is not None and b.add(job)
    return b


def drive(b, rw, temps_list, t0=0.0, **kw):
    """The service's own order: the race watch, then the jobs."""
    out = []
    for k, temps in enumerate(temps_list):
        s = snap(temps, t=t0 + k, **kw)
        out += rw.update(s) + b.due(s, rw, None)
    return [m.text for m in out]


def test_called_once_when_all_four_are_in_the_games_window():
    b, rw = book(), RaceWatch()
    assert drive(b, rw, [[40.0] * 4, [80.0, 80.0, 80.0, 69.0]] * 3) == []            # one tyre still cold
    said = drive(b, rw, [[75.0, 80.0, 76.0, 78.0]] * 10, t0=10)                      # and no second, automatic call
    assert said == ["As you asked: all four tyres are in the window, seventy-five to eighty degrees."]
    assert b.jobs == []
    assert drive(b, rw, [[60.0] * 4] * 3 + [[80.0] * 4] * 5, t0=30) == []


def test_named_temperature_is_called_once_and_leaves_the_automatic_call_alone():
    b, rw = book("tyres_reach", value=85), RaceWatch()
    said = drive(b, rw, [[40.0] * 4] + [[84.0, 90.0, 90.0, 90.0]] * 5 + [[85.0, 90.0, 90.0, 90.0]] * 5)
    assert sum("up to temperature" in x for x in said) == 1
    assert [x for x in said if "As you asked" in x] == ["As you asked: all four tyres have reached eighty-five degrees."]
    assert b.jobs == []


def test_already_warm_is_told_at_once_but_never_on_one_reading_or_in_the_pits():
    b, rw = book(), RaceWatch()
    assert drive(b, rw, [[80.0] * 4] * 5, in_pits=True) == []
    assert drive(b, rw, [[80.0] * 4, [60.0] * 4, [80.0] * 4, [60.0] * 4], t0=5) == []
    assert len(drive(b, rw, [[80.0] * 4] * 5, t0=9)) == 1


def test_a_tyre_over_the_window_is_named():
    said = drive(book(), RaceWatch(), [[80.0, 112.0, 80.0, 80.0]] * 3)
    assert len(said) == 1 and "front right is over the window" in said[0] and "all four" not in said[0]


def test_without_a_window_from_the_game_the_call_says_rule_of_thumb():
    said = drive(book(lmu=True), RaceWatch(), [[90.0] * 4] * 3, lmu=True)
    assert len(said) == 1 and "rule of thumb" in said[0]


@pytest.mark.parametrize("value", [0, 400, None, "hot", float("nan")])
def test_a_temperature_that_makes_no_sense_is_refused(value):
    assert jobs.parse({"when": "when", "cond": "tyres_reach", "value": value}, snap([40.0] * 4)) is None


def test_null_value_is_fine_for_the_window_and_no_temperatures_is_refused():
    assert jobs.parse({"when": "when", "cond": "tyres_in_window", "value": None}, snap([40.0] * 4))
    assert jobs.parse({"when": "when", "cond": "tyres_in_window"}, snap(None)) is None


def test_bad_readings_wait_and_other_jobs_go_on():
    b, rw = book(), RaceWatch()
    b.add(jobs.parse({"when": "when", "cond": "rain"}, snap([40.0] * 4)))
    out = b.due(snap(None, raining=0.5), rw, None) + b.due(snap(["x"] * 4, raining=0.5, car="odd"), rw, None)
    assert [m.text for m in out] == ["As you asked: rain."] and len(b.jobs) == 2


def test_asked_twice_is_one_call_and_the_engineer_knows_the_shapes():
    b = book()
    assert b.add(jobs.parse({"when": "when", "cond": "tyres_in_window"}, snap([40.0] * 4))) and len(b.jobs) == 1
    assert all(c in ask.SYSTEM for c in jobs.CONDITIONS)
