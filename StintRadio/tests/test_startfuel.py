"""Race start fuel from qualifying: the rate from clean laps, the litres for a race length with a lap in hand, the call
at the race start, the facts line, the lookup tool and the question parser."""
from stintradio import startfuel as SF
from stintradio.service import LiveService


def _snap(lap, fuel, t, in_pits=False, laps=None, cap=100.0):
    me = {"id": 1, "place": 1, "cls": "GT3", "me": True, "name": "Me", "dist": 0.0, "in_pits": in_pits,
          "laps": lap - 1 if laps is None else laps, "penalties": 0, "finish": 0, "pit_state": 0, "flag": 0}
    return {"session": 5, "t": t, "end_t": -1.0, "max_laps": 1_000_000, "phase": 5, "yellow_state": 0,
            "sector_flags": [0, 0, 0], "raining": 0.0, "wetness": 0.0, "track_len": 4000.0, "me": me, "cars": [me],
            "fuel": fuel, "fuel_cap": cap, "wear": [1.0] * 4, "impact_t": 0.0, "impact_mag": 0.0, "lap": lap, "tyre": ""}


def _drive(q, laps, kind="qualifying", start_lap=1, fuel=60.0, t=0.0):
    """Feed one snapshot a second through each (litres, seconds, pitted) lap."""
    lap = start_lap
    q.update(_snap(lap, fuel, t), kind, "Spa", "GT3")
    for used, secs, pitted in laps:
        for k in range(1, int(secs)):
            q.update(_snap(lap, fuel - used * k / secs, t + k, in_pits=pitted and k == 5), kind, "Spa", "GT3")
        fuel, t, lap = fuel - used, t + secs, lap + 1
        q.update(_snap(lap, fuel, t), kind, "Spa", "GT3")
    return fuel, t, lap


def test_start_fuel_sums_and_rounds_up_with_a_lap_in_hand():
    n = SF.start_fuel(2.84, laps=20, cap=100)
    assert (n.litres, n.laps, n.over_cap) == (60, 20, False)          # 2.84 * 21 = 59.64 -> 60
    t = SF.start_fuel(3.0, minutes=30, lap_time=125.0)                 # 1800 / 125 = 14.4 -> 15 laps, + 1
    assert (t.litres, t.laps) == (48, 15)
    assert SF.start_fuel(3.0, laps=40, cap=100).over_cap                 # 123 l does not fit
    assert SF.start_fuel(0, laps=10) is None and SF.start_fuel(3.0) is None
    assert SF.start_fuel(3.0, minutes=30) is None                       # a timed race needs a lap time


def test_rate_from_clean_qualifying_laps_only():
    q = SF.QualiFuel()
    _drive(q, [(3.5, 140, True),        # out-lap through the pit lane: left out
               (3.0, 120, False), (3.1, 121, False),
               (1.5, 150, False),       # cool-down lap, over 107 % of the best: left out
               (2.0, 130, True)])       # in-lap: left out
    per, src, n, best = q.rate()
    assert src == "qualifying" and n == 2 and abs(per - 3.05) < 1e-9 and best == 120


def test_refuel_and_session_change_are_not_laps():
    q = SF.QualiFuel()
    fuel, t, lap = _drive(q, [(3.0, 120, False)])
    q.update(_snap(lap, fuel + 20, t + 1), "qualifying", "Spa", "GT3")
    q.update(_snap(lap + 1, fuel + 17, t + 121), "qualifying", "Spa", "GT3")
    assert q.rate()[2] == 1                                       # the refuelled lap's fuel went up: not a lap
    assert all(u > 0 for u, _ in q.laps["qualifying"])
    q.update(_snap(1, 50.0, 0.0), "qualifying", "Monza", "GT3")       # another track: nothing measured applies
    assert q.rate() is None


def test_practice_is_used_until_qualifying_has_a_lap():
    q = SF.QualiFuel()
    _drive(q, [(2.0, 120, False)], kind="practice")
    assert q.rate()[1] == "practice"
    _drive(q, [(3.0, 118, False)], kind="qualifying", start_lap=1)
    assert q.rate()[1] == "qualifying" and q.rate()[0] == 3.0


def test_race_start_call_once_with_the_fuel_in_the_car():
    q = SF.QualiFuel()
    _drive(q, [(3.0, 120, False), (3.0, 121, False)])
    race = {"laps": 20, "minutes": 0}
    out = q.update(_snap(1, 40.0, 0.0, laps=0), "race", "Spa", "GT3", race)
    assert len(out) == 1 and out[0].kind == "fuel"
    text = out[0].text
    assert "sixty-three litres" in text and "twenty laps" in text and "lap in hand" in text and "short" in text
    assert q.update(_snap(1, 40.0, 1.0, laps=0), "race", "Spa", "GT3", race) == []      # said once
    q2 = SF.QualiFuel()
    _drive(q2, [(3.0, 120, False)])
    assert q2.update(_snap(3, 40.0, 0.0, laps=2), "race", "Spa", "GT3", race) == []     # race already under way
    assert SF.QualiFuel().update(_snap(1, 40.0, 0.0, laps=0), "race", "Spa", "GT3", race) == []   # nothing measured


def test_bad_snapshots_never_raise():
    q = SF.QualiFuel()
    for bad in (None, {}, {"me": None}, {"me": {"in_pits": False}, "lap": "x", "fuel": None, "t": 0}):
        assert q.update(bad, "qualifying", "Spa", "GT3") == []


def test_race_length_from_the_question():
    assert SF.race_length("how much fuel for a 20 lap race") == (20.0, 0.0)
    assert SF.race_length("race is 45 minutes, fuel to start?") == (0.0, 45.0)
    assert SF.race_length("start fuel for two hours") == (0.0, 120.0)
    assert SF.race_length("fuel for a 1.5 hour race") == (0.0, 90.0)
    assert SF.race_length("fuel for a half hour race") == (0.0, 30.0)
    assert SF.race_length("twenty laps, how much fuel") == (20.0, 0.0)
    assert SF.race_length("how much fuel do I need") == (0.0, 0.0)


def test_engineer_facts_question_and_tool():
    from stintradio import ask, tools
    svc = LiveService("x")
    assert "START FUEL" not in ask.facts(svc)
    assert "No clean" in tools.run(svc, {"tool": "start_fuel", "laps": 20})
    _drive(svc.start_fuel, [(2.5, 100, False), (2.5, 101, False)])
    assert "START FUEL" in ask.facts(svc) and "2.50 litres a lap" in ask.facts(svc)
    assert "53 litres" in tools.run(svc, {"tool": "start_fuel", "laps": 20})          # 2.5 * 21 = 52.5 -> 53
    assert "Give the race length" in tools.run(svc, {"tool": "start_fuel"})
    assert '"tool":"start_fuel"' in tools.DESCRIPTION
    assert "53 litres" in ask.start_fuel_fact(svc, "how much fuel to start a 20 lap race")
    assert ask.start_fuel_fact(svc, "what's my gap to the car ahead in 20 laps") == ""
    assert "START FUEL" in ask.SYSTEM
