"""The race leader's typical lap from one reading a second, and the driver's corners against it. The cars are simulated with known
braking points and corner speeds, so the estimates can be checked against the truth."""
import math
import struct
from types import SimpleNamespace

import pytest

from stintradio import ask, leaderpace as P, tools
from stintradio.laps import Lap
from stintradio.service import LiveService
from test_fieldtimes import _car, _snap

L = 4000.0
APEX = {1: 900.0, 2: 1900.0, 3: 3100.0}


def _drive(slow, late=0.0, top=70.0, brake=14.0, hz=100):
    """One flying lap as [(d, v, t)]: full speed `top` m/s, braking (m/s^2) so as to be at slow[n] at each apex, `late` metres
    moves every braking point (the car then brakes harder), 5 m/s^2 out of the corners."""
    marks = [(APEX[n] - (top ** 2 - v ** 2) / (2 * brake) + late, APEX[n], v) for n, v in slow.items()]
    out, d, v, t, dt = [], 0.0, top, 0.0, 1 / hz
    while d < L:
        out.append((d, v, t))
        zone = next((m for m in marks if m[0] <= d < m[1]), None)
        if zone:
            a = -(top ** 2 - zone[2] ** 2) / (2 * (zone[1] - zone[0]))
            v = max(zone[2], v + a * dt)
        else:
            v = min(top, v + 5.0 * dt)
        d += v * dt
        t += dt
    return out


LEADER = {1: 20.0, 2: 30.0, 3: 40.0}
DRIVER = {1: 20.0, 2: 26.0, 3: 40.0}          # turn 2: 4 m/s (14 km/h) slower at the apex


def _brake_at(slow, n, top=70.0, brake=14.0):
    return APEX[n] - (top ** 2 - slow[n] ** 2) / (2 * brake)


def _corners():
    return [SimpleNamespace(n=n, name=f"corner {n}", apex=a, entry=a - 230, lo=max(0.0, a - 400), brake=a - 170) for n, a in APEX.items()]


def _mine(slow=DRIVER, late=0.0):
    pts = _drive(slow, late, hz=50)
    return Lap("Ring", "Car", round(pts[-1][2], 3), "live", [[d, v * 3.6, 0.0, 100.0, 0.0, 0.0, t] for d, v, t in pts])


def _race(book, laps=5, slow=LEADER, step=1.02, cls="GT3", pits_on=None, start=100.0, speed=1.0, lead_me=False, jitter=0.0):
    """Feed `laps` laps of the leader once a second; returns the last snapshot."""
    lap = _drive(slow)
    whole, i, snap = lap[-1][2] + 0.01, 0, None
    t = 0.0
    while t < laps * whole + 1.5:
        n, into = int(t // whole), t % whole
        d, v, _ = lap[min(int(into * 100), len(lap) - 1)]
        lead = _car(1, 1, cls, 90.0, 90.0, name="Ana Lead #7", me=lead_me)
        lead.update({"dist": d, "speed": v * speed, "in_pits": n == pits_on})
        me = _car(2, 2, "GT3", 91.0, 91.0, me=not lead_me)
        me.update({"dist": 5.0, "speed": 0.0})
        snap = _snap([lead, me])
        snap.update({"track_len": L, "clock": start + t + jitter * (i % 2), "t": 0.0})
        book.update(snap)
        i += 1
        t += step
    return snap


def _svc(**kw):
    svc = LiveService("x")
    svc.snap = _race(svc.leader_pace, **kw)
    svc.sample = None
    svc.recent_laps = {3: _mine(), 4: _mine(), 5: _mine()}
    svc.coach = SimpleNamespace(corners=_corners())
    return svc


def test_the_typical_lap_is_right_from_one_reading_a_second():
    book = P.LeaderPace()
    _race(book)
    laps, truth = book.clean(1), _drive(LEADER)
    assert len(laps) >= P.MIN_LAPS
    for t, lap in laps:
        assert len(lap) < 90 and abs(t - truth[-1][2]) < 0.15
    for n, v in LEADER.items():
        got = sorted(P.min_speed(l, APEX[n] - 60, APEX[n] + 60) for _, l in laps)[len(laps) // 2]
        assert abs(got - v) * 3.6 < 9, (n, got * 3.6, v * 3.6)
        at = P.braking_point([l for _, l in laps], APEX[n] - 400, APEX[n], got)
        assert at is not None and abs(at - _brake_at(LEADER, n)) < 15, (n, at, _brake_at(LEADER, n))


def test_the_corner_that_loses_time_is_found_and_the_same_corners_are_level():
    svc = _svc()
    rows = P.compare([l for _, l in svc.leader_pace.clean(1)], [P.thin(_mine().samples, k / P.PHASES) for k in range(P.PHASES)], _corners(), L)
    by = {r["corner"].n: r for r in rows}
    assert rows[0]["corner"].n == 2 and len(rows) == 3
    truth = _mine().time - _mine(LEADER).time
    assert abs(by[2]["loss"] - truth) < 0.1
    assert 9 < by[2]["lead_kmh"] - by[2]["mine_kmh"] < 20                   # really 14
    for n in (1, 3):
        assert abs(by[n]["loss"]) < 0.1 and abs(by[n]["lead_kmh"] - by[n]["mine_kmh"]) < 6 and abs(by[n]["brake"]) < 12


@pytest.mark.parametrize("late", [-30.0, 30.0])
def test_earlier_and_later_braking_have_the_right_sign_and_size(late):
    book = P.LeaderPace()
    _race(book)
    mine = [P.thin(_mine(LEADER, late).samples, k / P.PHASES) for k in range(P.PHASES)]
    for r in P.compare([l for _, l in book.clean(1)], mine, _corners(), L):
        assert abs(r["brake"] - late) < 15, (r["corner"].n, r["brake"])


def test_laps_with_pits_holes_jumps_or_wrong_speeds_are_thrown_away():
    good, pits, kmh = P.LeaderPace(), P.LeaderPace(), P.LeaderPace()
    _race(good)
    _race(pits, pits_on=2)
    _race(kmh, speed=3.6)                                                    # speeds that do not fit the distances
    assert len(pits.clean(1)) < len(good.clean(1)) and kmh.clean(1) == []
    slow = P.LeaderPace()
    _race(slow, step=3.0)                                                    # holes between the readings
    assert slow.clean(1) == []
    assert not P.fits((0, 50, 0.0), (500, 50, 1.0)) and not P.fits((100, 50, 0.0), (90, 50, 1.0)) and P.fits((0, 50, 0), (50, 50, 1))


def test_a_slow_lap_is_not_a_clean_one():
    book = P.LeaderPace()
    _race(book, laps=3)
    n = len(book.clean(1))
    rec = book.cars[1]
    rec.laps.append([(d, v / 1.1, t * 1.1) for d, v, t in rec.laps[0]])
    assert len(book.clean(1)) == n


def test_a_restart_another_track_or_another_session_starts_over():
    book = P.LeaderPace()
    snap = _race(book)
    book.update({**snap, "clock": 5.0})
    assert book.clean(1) == []
    _race(book, start=10.0)
    book.update({**snap, "clock": 9999.0, "track_len": 5000.0})
    assert book.clean(1) == []
    svc = _svc()
    svc._new_session(SimpleNamespace(track="Ring", car="Car", track_len=L, t=0.0), {})
    assert svc.leader_pace.cars == {}
    practice = P.LeaderPace()
    practice.update({**snap, "session": 0})
    assert practice.cars == {}


def test_only_leaders_are_recorded_and_the_number_of_cars_is_limited():
    book = P.LeaderPace()
    for k in range(20):
        first = {**_car(100 + k, 1, "LMP2", 80, 80), "speed": 50.0}
        mine = {**_car(50, 2, "GT3", 90, 90), "speed": 50.0}
        snap = _snap([first, mine, {**_car(3, 3, "GT3", 91, 91, me=True), "speed": 50.0}, {**_car(4, 4, "GT3", 91, 91), "speed": 50.0}])
        book.update({**snap, "clock": float(k)})
    assert 50 in book.cars and 119 in book.cars and 4 not in book.cars and 3 not in book.cars and len(book.cars) <= P.MAX_CARS


def test_report_names_corner_speed_braking_and_time():
    txt = P.report(_svc())
    assert txt.startswith("LEADER'S CORNERS (approximate") and "Race leader Ana Lead, class GT3:" in txt
    assert "Most time lost: turn 2: 0." in txt and "minimum speed about" in txt and "from 3)" not in txt
    assert "part of the difference is the car" not in txt and "Class leader" not in txt
    assert "Most time lost: turn 2" in P.lookup(_svc())


def test_report_notes_another_class_and_says_what_is_missing():
    svc = _svc(cls="LMP2")
    txt = P.report(svc)
    assert "class LMP2 (not the driver's class, GT3: part of the difference is the car)" in txt
    assert "only 0 of the 3 clean laps" in P.report(_svc(laps=0))
    svc.recent_laps = {}
    assert "no clean lap this session" in P.report(svc)
    assert P.report(_svc(lead_me=True)) == "" and "driver leads" in P.lookup(_svc(lead_me=True))
    for c in svc.snap["cars"]:
        c.pop("speed")
    assert "gives no speed for other cars" in P.report(svc)
    assert P.report(LiveService("x")) == ""


def test_the_engineer_gets_it_when_asked():
    svc = _svc()
    q = "compare my minimum corner speeds and braking points with the leader"
    assert "LEADER'S CORNERS" in ask.leader_fact(svc, q) and "LEADER COMPARISON" in ask.leader_fact(svc, q)
    assert ask.leader_fact(svc, "how much fuel do I have") == ""
    assert "turn 3" in tools.run(svc, {"tool": "leader_corners"}) and '"tool":"leader_corners"' in tools.DESCRIPTION
    assert "LEADER'S CORNERS" in ask.SYSTEM
    svc.leader_pace = "nonsense"
    assert "LEADER COMPARISON" in ask.leader_fact(svc, q)                     # a fault here leaves the rest of the answer


@pytest.mark.parametrize("q", [
    "compare my minimum corner speeds with the leader", "give me my braking points against the leader",
    "where does the leader brake compared to me", "how much am I losing to the leader in each corner",
    "call out my braking points against the leader's", "Hey Bono, compare my braking points with P1"])
def test_the_question_reaches_claude_with_the_facts_not_a_switch(q, tmp_path):
    clip = tmp_path / "a" / "ask.wav"
    clip.parent.mkdir()
    clip.write_bytes(b"x")
    seen = []

    def create(model="", messages=()):
        seen.append(messages[0]["content"])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"reply": "Turn two, about four tenths."}')])
    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    svc = _svc()
    svc.coach = None                                                          # (a stub ask.facts cannot read)
    ans = ask.handle(clip, svc, "k", client, post=lambda *a: ('{"text": "%s"}' % q).encode())
    assert ans.reply == "Turn two, about four tenths." and ans.command is None
    assert "Race leader Ana Lead" in seen[0]


def test_the_switches_still_work():
    assert ask.parse_command("bring back the braking calls") == "brakes_on"
    assert ask.parse_command("call the braking boards") == "marks_on"
    assert ask.parse_command("stop the braking calls") == "brakes_off"


def test_the_live_loop_feeds_it_and_a_fault_does_not_stop_the_rest():
    """One turn of the real loop, with a made-up game."""
    lead, me = {**_car(1, 1, "GT3", 90, 90), "speed": 50.0}, {**_car(2, 2, "GT3", 91, 91, me=True), "speed": 40.0}
    snap = {**_snap([lead, me]), "clock": 10.0}
    svc = LiveService("x")
    svc.engineer, svc.watch = SimpleNamespace(race=lambda *a: []), SimpleNamespace(update=lambda s: [])
    svc._follow_game = lambda *a: None                                        # never look for a game that is really running

    def once():
        svc.stop_flag = True                                                  # whatever happens after this, one turn only
    svc.reader = SimpleNamespace(sample=once, race_gaps=lambda: None, race_snapshot=lambda: snap, setup=dict)
    svc._loop()
    assert list(svc.leader_pace.cars) == [1] and svc.leader_pace.cars[1].cur == [(0.0, 50.0, 10.0)]
    svc.leader_pace, svc.stop_flag, svc._race_check, svc.error = None, False, 0.0, ""
    svc._loop()
    assert "leader_pace" not in svc.error and svc.snap is snap


def test_lmu_speed_comes_from_the_records_own_velocity():
    from stintradio.reader import LiveReader
    r = LiveReader.__new__(LiveReader)
    r.vs = {"mLocalVel": (8, "TelemVect3", 1)}
    assert r._speed(struct.pack("<4d", 0.0, 3.0, 0.0, -4.0)) == 5.0
    r.vs = {}
    assert r._speed(b"") is None


def test_raceroom_gives_each_cars_speed_and_a_running_clock():
    from stintradio import r3e_reader as R
    from test_stintradio import _r3e_frame, _r3e_reader
    b = bytearray(_r3e_frame())
    struct.pack_into("<f", b, R.DRIVERS_AT + R.D["speed"], 61.5)
    snap = _r3e_reader(bytes(b)).race_snapshot()
    assert snap["clock"] == 100.0 and abs(snap["cars"][0]["speed"] - 61.5) < 1e-6
    assert math.isclose(snap["t"], 300.0)                                     # what the race watcher uses is unchanged
