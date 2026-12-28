"""Where the driver loses time to the class leader: sectors from the game's timing, corners from the leader's
recorded lap, the engineer's facts and the `leader` lookup, and both readers' sector fields."""
import struct
from types import SimpleNamespace

from stintradio import laps as LP
from stintradio import leadergap as G
from stintradio.service import LiveService
from test_fieldtimes import _car, _snap


def _with_secs(car, last, best):
    car.update({"sec_last": last, "sec_best": best})
    return car


FIELD = [
    _with_secs(_car(1, 1, "GT3", 91.0, 90.0, name="Ana Lead #7"), [30.0, 61.0, 91.0], [29.8, 60.4, 90.0]),
    _with_secs(_car(2, 2, "GT3", 92.0, 91.0, me=True), [30.5, 61.2, 92.0], [30.0, 61.2, 91.0]),
    _with_secs(_car(3, 3, "LMP2", 85.0, 84.0, name="Quick Proto"), [28.0, 56.0, 85.0], [27.0, 55.0, 84.0]),
]


def _lap(pace, track="Test Ring", n=3000, time_name="", driver=""):
    """A lap over n metres sampled every 10 m; pace(d) = seconds per metre at d."""
    t, samples = 0.0, []
    for d in range(0, n + 1, 10):
        samples.append([float(d), 100.0, 0.0, 100.0, 0.0, 0.0, round(t, 4)])
        t += pace(d) * 10
    return LP.Lap(track, "Car", round(samples[-1][6], 3), "live", samples, driver=driver)


CORNERS = [SimpleNamespace(n=1, name="corner one", entry=200.0), SimpleNamespace(n=2, name="Hairpin", entry=1200.0),
           SimpleNamespace(n=3, name="corner three", entry=2200.0)]


def test_split_cumulative_sectors_and_reject_missing():
    assert G.split([30.0, 61.2, 92.0]) == [30.0, 31.2, 30.8]
    for bad in ([-1, -1, -1], [0, 0, 0], [30.0, 20.0, 92.0], [30.0, 61.0], None, ["x", 1, 2], [1.0, 2.0, 5.0]):
        assert G.split(bad) is None


def test_sector_gaps_against_the_class_leader_not_another_class():
    g = G.sector_gaps(_snap(FIELD))
    assert g["leader"] == "Ana Lead" and not g["lead"]
    assert g["best"] == [0.2, 0.6, 0.2]                    # sectors 30.0/31.2/29.8 against 29.8/30.6/29.6
    assert g["last"] == [0.5, -0.3, 0.8]                   # 30.5/30.7/30.8 against 30.0/31.0/30.0
    assert G._worst(g["best"]) == "S2" and G._worst([-0.1, -0.2, -0.3]) == ""


def test_leading_the_class_and_missing_times():
    lead_me = [_with_secs(_car(1, 1, "GT3", 91.0, 90.0, me=True), [30, 61, 91], [30, 60, 90]),
               _with_secs(_car(2, 2, "GT3", 92.0, 91.0), [30, 61, 92], [30, 61, 91])]
    assert G.sector_gaps(_snap(lead_me)) == {"leader": "Driver 1", "lead": True}
    no_secs = [{k: v for k, v in c.items() if not k.startswith("sec_")} for c in FIELD]    # an adapter without sectors
    g = G.sector_gaps(_snap(no_secs))
    assert g["best"] is None and g["last"] is None
    assert G.sector_gaps(None) == {} and G.sector_gaps({"cars": []}) == {}


def test_time_at_interpolates_and_skips_repeats():
    lap = _lap(lambda d: 0.02)
    assert abs(G.time_at(lap.samples, 105.0) - 2.1) < 1e-6
    assert G.time_at(lap.samples, -5) is None and G.time_at(lap.samples, 5000) is None
    assert G.time_at([[0, 0, 0, 0, 0, 0, 0.0], [0, 0, 0, 0, 0, 0, 1.0], [10, 0, 0, 0, 0, 0, 2.0]], 5) == 1.0


def test_corner_gaps_find_where_the_time_goes():
    lead = _lap(lambda d: 0.02, driver="Ana Lead")
    # the driver loses 0.02 s/m * 50% over 1200-1300 (1 s, the hairpin) and a little after 2200 (0.2 s)
    mine = _lap(lambda d: 0.03 if 1200 <= d < 1300 else 0.022 if 2200 <= d < 2300 else 0.02)
    cg = G.corner_gaps(mine, lead, CORNERS)
    assert [c.n for c, _ in cg] == [2, 3, 1]
    assert abs(cg[0][1] - 1.0) < 0.02 and abs(cg[1][1] - 0.2) < 0.02 and abs(cg[2][1]) < 0.01
    assert G.corner_gaps(None, lead, CORNERS) == [] and G.corner_gaps(mine, lead, []) == []


def _svc(snap=None, mine=None, lead=None):
    svc = LiveService("x")
    svc.snap = snap
    svc.sample = SimpleNamespace(track="Test Ring")
    if mine is not None:
        svc.recent_laps = {3: mine}
    if lead is not None:
        svc.leader_laps = [lead]
    svc.coach = SimpleNamespace(corners=CORNERS)
    return svc


def test_report_sectors_and_corners():
    lead = _lap(lambda d: 0.02, driver="Ana Lead")
    mine = _lap(lambda d: 0.03 if 1200 <= d < 1300 else 0.0195 if d >= 2200 else 0.02)
    txt = G.report(_svc(_snap(FIELD), mine, lead))
    assert txt.startswith("LEADER COMPARISON") and "Class leader: Ana Lead." in txt
    assert "Sectors, best laps (the game's timing): S1 0.20 s slower, S2 0.60 s slower, S3 0.20 s slower" in txt
    assert "most lost in S2" in txt and "Sectors, last laps" in txt and "S2 0.30 s quicker" in txt
    assert "most lost in turn 2 (Hairpin) 1.00 s" in txt and "Ana Lead's fastest recorded lap" in txt
    assert "Quickest against the leader: turn 3" in txt and "turn 1" not in txt     # level corners are not named
    only_secs = G.report(_svc(_snap(FIELD)))
    assert "Corner by corner is not known from telemetry" in only_secs and "most lost in S2" in only_secs
    assert G.report(_svc()) == ""
    assert "Nothing to compare" in G.lookup(_svc())


def test_engineer_gets_it_only_when_asked_and_the_lookup():
    from stintradio import ask, tools
    svc = _svc(_snap(FIELD))
    q = "Compare my sector times with the class leader's and say which sectors and corners lose the most time"
    assert "LEADER COMPARISON" in ask.leader_fact(svc, q)
    assert ask.leader_fact(svc, "how much fuel do I have") == ""
    svc.sample, svc.coach = None, None                        # (stubs ask.facts cannot read)
    assert "LEADER COMPARISON" not in ask.facts(svc)          # not in every prompt
    assert "LEADER COMPARISON" in ask.leader_fact(svc, "where am I losing to the leader")
    assert "Ana Lead" in tools.run(svc, {"tool": "leader"}) and '"tool":"leader"' in tools.DESCRIPTION
    assert "LEADER COMPARISON" in ask.SYSTEM
    svc.snap = {"cars": "nonsense"}
    assert ask.leader_fact(svc, q) == ""                        # bad data never stops an answer


def test_raceroom_snapshot_carries_each_cars_sector_times():
    from stintradio import r3e_reader as R
    from test_stintradio import _r3e_frame, _r3e_reader
    b = bytearray(_r3e_frame())
    for k, (prev, best) in enumerate([((30.0, 61.0, 91.0), (29.8, 60.4, 90.0)), ((-1.0,) * 3, (-1.0,) * 3)]):
        o = R.DRIVERS_AT + k * R.RECORD
        struct.pack_into("<3f", b, o + R.D["lap_prev"] - 8, *prev)
        struct.pack_into("<3f", b, o + R.D["lap_best"] - 8, *best)
    snap = _r3e_reader(bytes(b)).race_snapshot()
    first = next(c for c in snap["cars"] if c["place"] == 1)
    assert [round(x, 2) for x in first["sec_best"]] == [29.8, 60.4, 90.0] and first["best"] == first["sec_best"][2]
    assert G.split(snap["me"]["sec_best"]) is None


def test_lmu_sector_fields_missing_from_the_header_give_none():
    from stintradio.reader import LiveReader
    r = LiveReader.__new__(LiveReader)
    r.vs = {"mLastSector1": (0, "double"), "mLastSector2": (8, "double"), "mLastLapTime": (16, "double")}
    vb = struct.pack("<3d", 30.0, 61.0, 91.0)
    assert r._sectors(vb, "mLastSector1", "mLastSector2", "mLastLapTime") == [30.0, 61.0, 91.0]
    assert r._sectors(vb, "mBestSector1", "mBestSector2", "mBestLapTime") == []
