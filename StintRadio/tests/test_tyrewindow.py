"""Tyres up to temperature: one call when all four tread temperatures reach the working window (made-up snapshots)."""
import struct

from stintradio.tyrewindow import TyreWindow, WARM_READS, COOL_READS, compound_window, readings


def snap(temps, t=0.0, tyre="Medium", in_pits=False, session=10, band=None, lmu=True):
    s = {"session": session, "t": t, "tyre": tyre, "me": {"in_pits": in_pits}}
    if lmu:
        s["car"] = {"tyre_c": list(temps)}
    else:
        s["tyre_tread_c"] = list(temps)
    if band is not None:
        s["tyre_band_c"] = band
    return s


def run(tw, temps_list, t0=0.0, **kw):
    out = []
    for k, temps in enumerate(temps_list):
        out += tw.update(snap(temps, t=t0 + k, **kw))
    return out


def test_out_lap_warm_up_is_called_once():
    tw = TyreWindow()
    lo = compound_window("Medium")[0]
    cold = [[lo - 30 + k] * 4 for k in range(10)]
    warm = [[lo + 5, lo + 6, lo + 4, lo + 7]] * (WARM_READS + 5)
    assert run(tw, cold) == []
    msgs = run(tw, warm, t0=10)
    assert len(msgs) == 1
    m = msgs[0]
    assert m.kind == "tyres" and m.priority == 1
    assert "up to temperature" in m.text and "mediums" in m.text and "You can push" in m.text
    assert "TYRE WINDOW" in tw.status() and "in the window" in tw.status() and "rule of thumb" in tw.status()


def test_one_cold_tyre_holds_the_call():
    tw = TyreWindow()
    lo = compound_window("Soft")[0]
    run(tw, [[lo - 20] * 4], tyre="Soft")
    assert run(tw, [[lo + 5, lo + 5, lo + 5, lo - 3]] * 10, t0=1, tyre="Soft") == []
    assert "rear right" in tw.status() and "cold" in tw.status()
    assert len(run(tw, [[lo + 5] * 4] * WARM_READS, t0=20, tyre="Soft")) == 1


def test_already_warm_when_first_seen_says_nothing():
    tw = TyreWindow()
    assert run(tw, [[95.0] * 4] * 20) == []


def test_a_brief_flicker_into_the_window_is_not_enough():
    tw = TyreWindow()
    run(tw, [[50.0] * 4])
    out = []
    for k in range(10):                       # warm, warm, cold ... never WARM_READS in a row
        out += tw.update(snap([95.0] * 4 if k % 3 != 2 else [70.0] * 4, t=1 + k))
    assert out == []


def test_a_pit_stop_with_new_cold_tyres_calls_again_but_not_in_the_pits():
    tw = TyreWindow()
    run(tw, [[50.0] * 4])
    assert len(run(tw, [[95.0] * 4] * 5, t0=1)) == 1
    assert run(tw, [[95.0] * 4] * 3, t0=10, in_pits=True) == []
    assert run(tw, [[60.0] * 4] * 3, t0=13) == []            # new set, cold on the out-lap
    assert len(run(tw, [[92.0] * 4] * 5, t0=16)) == 1


def test_leaving_the_pits_still_warm_says_nothing():
    tw = TyreWindow()
    run(tw, [[50.0] * 4])
    run(tw, [[95.0] * 4] * 5, t0=1)
    run(tw, [[95.0] * 4] * 3, t0=10, in_pits=True)
    assert run(tw, [[95.0] * 4] * 10, t0=13) == []


def test_cooled_right_down_behind_a_safety_car_calls_them_back():
    tw = TyreWindow()
    run(tw, [[50.0] * 4])
    run(tw, [[95.0] * 4] * 5, t0=1)
    lo = compound_window("Medium")[0]
    assert run(tw, [[lo - 15] * 4] * (COOL_READS + 2), t0=10) == []
    msgs = run(tw, [[lo + 5] * 4] * 5, t0=40)
    assert len(msgs) == 1 and "back in the window" in msgs[0].text
    # a short dip does not re-arm
    assert run(tw, [[lo - 15] * 4] * 3 + [[lo + 5] * 4] * 5, t0=60) == []


def test_a_hot_tyre_is_named():
    tw = TyreWindow()
    run(tw, [[50.0] * 4])
    msgs = run(tw, [[90.0, 118.0, 90.0, 90.0]] * WARM_READS, t0=1)
    assert len(msgs) == 1 and "front right is running hot" in msgs[0].text and "push" not in msgs[0].text


def test_the_games_own_window_is_used_when_given_raceroom():
    band = [(60.0, 90.0)] * 4
    tw = TyreWindow()
    run(tw, [[40.0] * 4], tyre="", band=band, lmu=False)
    msgs = run(tw, [[65.0] * 4] * WARM_READS, t0=1, tyre="", band=band, lmu=False)
    assert len(msgs) == 1 and "all four are in the window" in msgs[0].text
    assert "the game's own window" in tw.status()


def test_new_session_or_compound_starts_over_and_bad_reads_are_ignored():
    tw = TyreWindow()
    run(tw, [[50.0] * 4])
    run(tw, [[95.0] * 4] * 5, t0=1)
    assert run(tw, [[30.0] * 4], t0=10, tyre="Wet") == []    # new compound, cold
    assert len(run(tw, [[60.0] * 4] * WARM_READS, t0=11, tyre="Wet")) == 1   # wets' window is lower
    assert readings({"car": {"tyre_c": [-273.0] * 4}}) is None
    assert readings({"car": {"tyre_c": [80.0] * 3}}) is None
    assert readings({"tyre_tread_c": [80.0] * 4, "tyre_band_c": [(0.0, 0.0)] * 4})[2] is False
    assert TyreWindow().update({"session": 10, "t": 0.0, "tyre": "", "me": {}}) == []


def test_racewatch_makes_the_call_and_survives_odd_snapshots():
    from stintradio.racewatch import RaceWatch
    me = {"id": 1, "place": 3, "cls": "Hypercar", "me": True, "dist": 1000.0, "in_pits": False, "laps": 0,
          "penalties": 0, "finish": 0, "pit_state": 0, "flag": 0}
    base = {"session": 0, "t": 0.0, "end_t": 0.0, "max_laps": 10, "phase": 5, "yellow_state": 0,
            "sector_flags": [0, 0, 0], "raining": 0.0, "wetness": 0.0, "track_len": 5000.0, "me": me, "cars": [me],
            "fuel": 50.0, "fuel_cap": 90.0, "wear": [1.0] * 4, "impact_t": 0.0, "impact_mag": 0.0, "lap": 1,
            "tyre": "Medium"}
    rw = RaceWatch("quiet")
    out = rw.update(dict(base, car={"tyre_c": [50.0] * 4}))
    for k in range(WARM_READS):
        out += rw.update(dict(base, t=1.0 + k, car={"tyre_c": [95.0] * 4}))
    assert [m.kind for m in out] == ["tyres"]
    assert rw.update(dict(base, car="not a dict")) == []


def test_facts_carry_the_tyre_window_line():
    from types import SimpleNamespace
    from stintradio import ask
    from stintradio.racewatch import RaceWatch
    rw = RaceWatch()
    rw.tyre_window.update(snap([70.0, 85.0, 85.0, 85.0]))
    svc = SimpleNamespace(sample=None, snap=None, watch=rw, ref_info={}, engineer=None, said_text=[])
    assert "TYRE WINDOW" in ask.facts(svc) and "front left 70 C cold" in ask.facts(svc)


def test_raceroom_snapshot_reads_the_games_window():
    from stintradio.r3e_reader import R3EReader, O
    b = bytearray(O["tyre_temp"] + 24 * 4 + 8)
    for k in range(4):
        struct.pack_into("<6f", b, O["tyre_temp"] + 24 * k, 80.0, 82.0, 84.0, 85.0, 70.0, 100.0)
    got = R3EReader._tyre_window(bytes(b))
    assert got["tyre_tread_c"] == [82.0] * 4 and got["tyre_band_c"] == [(70.0, 100.0)] * 4
    assert R3EReader._tyre_window(bytes(len(b))) == {}
