"""Weather for the engineer: rain spells (start and length), the track wetness trend and time to wets / slicks, the
forecast only when the snapshot carries one, RaceRoom's "no weather data", the facts, the lookup and the weather job."""
from stintradio import weather as W
from stintradio.jobs import JobBook, parse, report
from stintradio.racewatch import RaceWatch
from stintradio.service import LiveService


def _snap(t, rain=0.0, wet=0.0, **extra):
    me = {"id": 1, "place": 3, "cls": "GT3", "me": True, "name": "Me", "dist": 0.0, "in_pits": False,
          "laps": 4, "penalties": 0, "finish": 0, "pit_state": 0, "flag": 0}
    return {"session": 10, "t": t, "end_t": 3600.0, "max_laps": 1_000_000, "phase": 5, "yellow_state": 0,
            "sector_flags": [0, 0, 0], "raining": rain, "wetness": wet, "track_len": 4000.0, "me": me, "cars": [me],
            "fuel": 40.0, "fuel_cap": 100.0, "wear": [1.0] * 4, "impact_t": 0.0, "impact_mag": 0.0, "lap": 5, "tyre": "",
            **extra}


def _feed(log, t0, t1, rain, wet0, wet1, **extra):
    """One snapshot a second from t0 to t1, the wetness moving in a straight line."""
    for t in range(int(t0), int(t1) + 1):
        f = (t - t0) / max(1, t1 - t0)
        log.update(_snap(float(t), rain, wet0 + (wet1 - wet0) * f, **extra))


def test_rain_spell_start_and_length():
    log = W.WeatherLog()
    _feed(log, 0, 120, 0.0, 0.0, 0.0)
    _feed(log, 121, 600, 0.4, 0.0, 0.3)                 # rain from 121 s
    assert len(log.spells) == 1 and log.spells[0].start == 121 and log.spells[0].end is None
    _feed(log, 601, 900, 0.0, 0.3, 0.25)                # stops at 601 s
    s = log.spells[0]
    assert s.end == 601 and s.length(900) == 480 and abs(s.peak - 0.4) < 1e-9
    txt = W.report(log, _snap(900.0))
    assert "Dry now" in txt and "stopped about 5 minutes ago after lasting about 8 minutes" in txt


def test_short_shower_between_stored_points_is_kept():
    log = W.WeatherLog()
    log.update(_snap(0.0))
    log.update(_snap(3.0, rain=0.3))                    # not a stored point (every 10 s), but a spell
    log.update(_snap(6.0, rain=0.0))
    assert len(log.spells) == 1 and log.spells[0].length(6.0) == 3.0


def test_wetness_trend_and_minutes_to_wets():
    log = W.WeatherLog()
    assert log.trend() is None
    _feed(log, 0, 30, 0.5, 0.05, 0.06)
    assert log.trend() is None                          # under a minute of readings
    _feed(log, 31, 300, 0.5, 0.06, 0.15)                # about 2 % a minute
    r = log.trend()
    assert 0.015 < r < 0.025
    kind, mins = log.to_threshold()
    assert kind == "wets" and 8 < mins < 13            # (35 - 15) / 2 = 10 minutes
    txt = W.report(log, _snap(300.0, 0.5, 0.15))
    assert "Raining now" in txt and "rising" in txt and "wet enough for wets" in txt
    assert "does not share its forecast" in txt        # no forecast in the snapshot: said, never guessed


def test_drying_trend_gives_minutes_to_slicks_and_steady_gives_none():
    log = W.WeatherLog()
    _feed(log, 0, 300, 0.0, 0.40, 0.30)                 # 2 % a minute down
    kind, mins = log.to_threshold()
    assert kind == "slicks" and 6 < mins < 9           # (30 - 15) / 2 = 7.5
    flat = W.WeatherLog()
    _feed(flat, 0, 300, 0.0, 0.2, 0.2)
    assert flat.to_threshold() is None and "steady" in W.report(flat, _snap(300.0, 0.0, 0.2))


def test_forecast_used_only_when_the_snapshot_has_one():
    fc = [{"in_s": 0, "rain": 0.0}, {"in_s": 600, "rain": 0.0}, {"in_s": 900, "rain": 0.5},
          {"in_s": 1500, "rain": 0.6}, {"in_s": 2100, "rain": 0.0}]
    log = W.WeatherLog()
    _feed(log, 0, 90, 0.0, 0.0, 0.0, forecast=fc)
    assert log.forecast_rain() == (900.0, 1200.0)
    txt = W.report(log, _snap(90.0))
    assert "rain expected in about 15 minutes, lasting about 20 minutes" in txt
    log.update(_snap(91.0, forecast=[{"in_s": 0, "rain": 0.0}, {"in_s": 600, "rain": 0.3}]))
    assert log.forecast_rain() == (600.0, None)        # runs past the end of the forecast
    log.update(_snap(92.0, forecast=[{"in_s": 0, "rain": 0.0}, {"bad": 1}]))
    assert log.forecast_rain() is None and "no rain in the game's forecast" in W.report(log, _snap(92.0))


def test_raceroom_has_no_weather_data_and_new_session_resets():
    log = W.WeatherLog()
    log.update(_snap(10.0, weather_data=False))
    assert W.report(log, _snap(10.0)) == "WEATHER: this game gives no rain, wetness or forecast data."
    log = W.WeatherLog()
    _feed(log, 100, 400, 0.4, 0.1, 0.2)
    log.update(_snap(5.0))                              # the clock went back: a new session
    assert log.spells == [] and len(log.points) == 1
    assert W.report(None, _snap(1.0)) == "" and W.report(W.WeatherLog(), _snap(1.0)) == ""
    log.update(None)
    log.update({"t": "x"})                              # bad snapshots are ignored


def test_cloud_is_read_when_given_and_bad_values_ignored():
    log = W.WeatherLog()
    log.update(_snap(0.0, cloud=0.8))
    assert "Cloud 80%" in W.report(log, _snap(0.0))
    log = W.WeatherLog()
    log.update(_snap(0.0, cloud=7.0))
    assert "Cloud" not in W.report(log, _snap(0.0))


def test_spoken_weather_job_uses_the_log():
    log = W.WeatherLog()
    _feed(log, 0, 300, 0.5, 0.06, 0.15)
    snap = _snap(300.0, 0.5, 0.15)
    said = report("weather", snap, RaceWatch(), None, log)
    assert said.startswith("Raining for five minutes") and "rising" in said and "wets in about" in said
    assert report("weather", _snap(1.0), RaceWatch(), None) == "Dry. Track wetness zero percent."   # no log: as before
    book = JobBook()
    book.add(parse({"when": "minutes", "n": 1, "topic": "weather"}, _snap(0.0)))
    out = book.due(_snap(400.0, 0.5, 0.15), RaceWatch(), None, log)
    assert len(out) == 1 and "Raining for" in out[0].text


def test_engineer_facts_question_and_tool():
    from stintradio import ask, tools
    svc = LiveService("x")
    assert ask.weather_fact(svc, "when is the rain coming") == ""          # no readings yet
    assert "No weather readings" in tools.run(svc, {"tool": "weather"})
    _feed(svc.weather, 0, 300, 0.5, 0.06, 0.15)
    svc.snap = _snap(300.0, 0.5, 0.15)
    f = ask.weather_fact(svc, "Read the weather forecast, when is rain expected and how long will it last?")
    assert "WEATHER" in f and "rising" in f
    assert ask.weather_fact(svc, "what's my gap to the car ahead") == ""
    assert "WEATHER" in tools.run(svc, {"tool": "weather"})
    assert '"tool":"weather"' in tools.DESCRIPTION and "WEATHER" in ask.SYSTEM
