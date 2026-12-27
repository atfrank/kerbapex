"""The other cars' lap times for the engineer: facts block, lookup tool and both readers' snapshot fields."""
import struct

from stintradio import fieldtimes as F
from stintradio.service import LiveService


def _car(i, place, cls, last, best, me=False, name=None):
    return {"id": i, "place": place, "cls": cls, "me": me, "name": name or f"Driver {i}", "dist": 0.0,
            "in_pits": False, "laps": 3, "penalties": 0, "finish": 0, "pit_state": 0, "flag": 0, "last": last, "best": best}


def _snap(cars):
    me = next(c for c in cars if c["me"])
    return {"session": 10, "t": 0.0, "end_t": 0.0, "max_laps": 10, "phase": 5, "yellow_state": 0,
            "sector_flags": [0, 0, 0], "raining": 0.0, "wetness": 0.0, "track_len": 5000.0, "me": me, "cars": cars,
            "fuel": 50.0, "fuel_cap": 90.0, "wear": [1.0] * 4, "impact_t": 0.0, "impact_mag": 0.0, "lap": 4, "tyre": "Medium"}


FIELD = [
    _car(1, 1, "Hypercar", 211.2, 209.95, name="Ana Lead #7"),
    _car(2, 2, "Hypercar", 212.0, 211.4, me=True),
    _car(3, 3, "Hypercar", -1.0, -1.0, name="No Lap Yet"),
    _car(4, 4, "GT3", 236.1, 234.5, name="Gt Fast"),
    _car(5, 5, "GT3", 237.0, 235.2),
]


def test_clock_and_missing_times():
    assert F.clock(103.4127) == "1:43.413" and F.clock(58.2) == "58.200" and F.clock(None) == "none"
    for bad in (-1, 0, None, "x", 1e9, float("nan")):
        assert F._t(bad) is None


def test_facts_give_class_bests_your_gap_and_every_car_near_you():
    text = F.facts(_snap(FIELD))
    assert text.startswith("FIELD LAP TIMES")
    assert "Hypercar 3:29.950 by Ana Lead" in text and "GT3 3:54.500 by Gt Fast" in text
    assert "Your best is 1.450 s off the class best." in text
    assert "P1 Ana Lead: last 3:31.200, best 3:29.950 (1.450 s quicker than your best)" in text
    assert "P2 you: last 3:32.000, best 3:31.400" in text and "P3 No Lap Yet: last none, best none" in text
    assert "#7" not in text and "Gt Fast:" not in text           # other classes only give their best, not each car


def test_no_times_no_block_and_leading_the_class_has_no_gap_line():
    assert F.facts(_snap([_car(1, 1, "GT3", -1, -1, me=True), _car(2, 2, "GT3", 0.0, 0.0)])) == ""
    assert F.facts(None) == "" and F.facts({"cars": []}) == "" and F.facts({"cars": [1, 2]}) == ""
    text = F.facts(_snap([_car(1, 1, "GT3", 100.0, 99.0, me=True), _car(2, 2, "GT3", 101.0, 100.0)]))
    assert "by you" in text and "off the class best" not in text and "1.000 s slower than your best" in text
    no_keys = [{k: v for k, v in c.items() if k not in ("last", "best")} for c in FIELD]   # an adapter without times
    assert F.facts(_snap(no_keys)) == ""


def test_a_big_class_keeps_the_leader_and_the_cars_around_you():
    cars = [_car(i, i, "GT3", 100.0 + i, 99.0 + i, me=(i == 20)) for i in range(1, 31)]
    text = F.facts(_snap(cars), limit=6)
    assert all(f"P{n} " in text for n in (18, 19, 21, 22))
    assert "P1 Driver 1" in text and "P20 you" in text and "P30 " not in text and "P5 " not in text


def test_lookup_by_class_mine_and_all():
    snap = _snap(FIELD)
    mine = F.lookup(snap, "mine")
    assert "Ana Lead" in mine and "Gt Fast" not in mine
    assert "Gt Fast" in F.lookup(snap, "gt3") and "Ana Lead" not in F.lookup(snap, "GT3")
    assert "Gt Fast" in F.lookup(snap, "all") and "Ana Lead" in F.lookup(snap, "all")
    assert "No class called" in F.lookup(snap, "LMP2") and "Hypercar" in F.lookup(snap, "LMP2")
    assert "No timing" in F.lookup(None)


def test_engineer_facts_and_the_times_tool():
    from stintradio import ask, tools
    svc = LiveService("x")
    svc.snap = _snap(FIELD)
    assert "FIELD LAP TIMES" in ask.facts(svc) and "Ana Lead" in ask.facts(svc)
    assert "Gt Fast" in tools.run(svc, {"tool": "times", "class": "GT3"})
    assert '"tool":"times"' in tools.DESCRIPTION
    svc.snap = None
    assert "FIELD LAP TIMES" not in ask.facts(svc)
    assert "No timing" in tools.run(svc, {"tool": "times"})


def test_raceroom_snapshot_carries_each_cars_last_and_best_lap():
    from stintradio import r3e_reader as R
    from test_stintradio import _r3e_frame, _r3e_reader
    b = bytearray(_r3e_frame())
    for k, (last, best) in enumerate([(91.25, 90.5), (-1.0, -1.0)]):
        o = R.DRIVERS_AT + k * R.RECORD
        assert R.D["lap_best"] + 4 <= R.D["delta_front"]          # inside the record, before the measured gap field
        struct.pack_into("<3f", b, o + R.D["lap_prev"] - 8, 30.0, 60.0, last)     # cumulative: S1, S1+S2, lap
        struct.pack_into("<3f", b, o + R.D["lap_best"] - 8, 29.0, 59.0, best)
    snap = _r3e_reader(bytes(b)).race_snapshot()
    first = next(c for c in snap["cars"] if c["place"] == 1)
    assert first["last"] == 91.25 and first["best"] == 90.5 and snap["me"]["best"] == -1.0
    text = F.facts(snap)
    assert "1:30.500" in text and "P2 you: last none, best none" in text
