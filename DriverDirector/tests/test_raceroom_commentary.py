from driverdirector import commentary as cm
from driverdirector import raceroom_commentary as rc
from driverdirector.raceroom_telemetry import DriverTelemetry, TelemetryFrame


def car(i, name, place, laps=0, kmh=150.0, front=2.0, behind=2.0, status=0, best=-1.0):
    return DriverTelemetry(i, name, place, place, 1000.0 - 10 * place, 0.1, 0, 0, 0, 1, laps, True, [-1, -1, -1], [-1, -1, best],
                           front, behind, False, 0, kmh / 3.6, 0, status)


def race():
    """A driver starts 3rd of 3, passes B at 60 s, follows A closely, sets a best lap and finishes 2nd at 300 s."""
    log = []
    for t in range(0, 320):
        me_place = 3 if t < 60 else 2
        kmh = 0.0 if t < 20 else 150.0
        laps = 0 if t < 120 else 1 if t < 220 else 2
        status = 1 if t >= 300 else 0
        best = 95.0 if t >= 220 else -1.0
        front = 0.6 if 150 <= t < 200 else 2.5
        me = car(0, "Sam Driver", me_place, laps, kmh, front, 3.0, status, best)
        a = car(1, "Alex Fast", 1, laps, kmh, status=status)
        b = car(2, "Bo Other", 2 if t < 60 else 3, laps, kmh)
        log.append((t + 5.0, TelemetryFrame("T", "L", sorted([me, a, b], key=lambda d: d.place))))
    return log


def test_scenes_from_the_telemetry():
    sc = rc.build_scenes(race(), "Sam Driver", 5.0, 320.0, track="Zandvoort", car="BMW M4 GT3", field=3,
                         day_text="Race day 2 of this week's tracks.")
    kinds = [s.kind for s in sc]
    assert kinds[0] == "track" and "Race day 2" in sc[0].facts and "third of three" in sc[0].facts
    assert "start" in kinds and "finish" in kinds and "overtake" in kinds and "battle" in kinds
    ov = next(s for s in sc if s.kind == "overtake")
    assert "third to second" in ov.facts and "Bo Other" in ov.facts
    fin = next(s for s in sc if s.kind == "finish")
    assert "second of three" in fin.facts and "one place better" in fin.facts and fin.t == 300.0
    assert all(s.slot >= 3.0 for s in sc) and [s.t for s in sc] == sorted(s.t for s in sc)
    assert all(not any(ch.isdigit() for ch in s.facts) for s in sc[1:])  # said in words (the car name may have digits)
    assert len({s.id for s in sc}) == len(sc)


def test_lap_words():
    assert rc.lap_words(97.7) == "one thirty-seven point seven"
    assert rc.lap_words(65.04) == "one oh five point zero"


def test_no_scenes_without_the_driver():
    assert rc.build_scenes(race(), "Nobody Here", 5.0, 320.0, track="T", car="C") == []


def test_the_earlier_races_give_a_form_guide_and_a_comparison():
    earlier = [("Monza", "Tatuus F4", 16, 28, 2), ("Zandvoort", "BMW M4 GT3", 14, 26, 2)]
    sc = rc.build_scenes(race(), "Sam Driver", 5.0, 320.0, track="Zandvoort", car="BMW M4 GT3", field=3,
                         earlier=earlier, day=2)
    form = next(s for s in sc if s.kind in ("form", "track") and "earlier races" in s.facts)
    assert "Monza in the Tatuus F4 on race day two: sixteenth of twenty-eight" in form.facts
    assert "race number two at Zandvoort" in form.facts
    fin = next(s for s in sc if s.kind == "finish")
    assert "Last time out at Zandvoort in the BMW M4 GT3, on race day two: fourteenth of twenty-six" in fin.facts
    assert "better" in fin.facts and "best finish of race day two" in fin.facts


def test_no_finish_flag_uses_the_last_lap_and_the_replays_result():
    log = [(t, TelemetryFrame("T", "L", [car(0, "Sam Driver", 2, laps=0 if t < 120 else 1 if t < 220 else 2),
                                        car(1, "Alex Fast", 1, laps=0 if t < 120 else 1 if t < 220 else 2)]))
           for t in range(0, 300)]
    sc = rc.build_scenes(log, "Sam Driver", 0.0, 300.0, track="T", car="C", field=2, final_place=2)
    fin = next(s for s in sc if s.kind == "finish")
    assert fin.t == 220.0 and "second of two" in fin.facts


def test_a_result_far_behind_the_running_place_is_not_a_flag_and_no_passes_after_the_end():
    def frame(t):
        laps = 0 if t < 120 else 1 if t < 220 else 2
        mine, other = (2, 1) if t < 250 else (1, 2)          # after the end the others leave: the order shuffles
        return TelemetryFrame("T", "L", sorted([car(0, "Sam Driver", mine, laps), car(1, "Alex Fast", other, laps)],
                                               key=lambda d: d.place))
    sc = rc.build_scenes([(t, frame(t)) for t in range(0, 300)], "Sam Driver", 0.0, 300.0, track="T", car="C",
                         field=6, final_place=6)
    fin = next(s for s in sc if s.kind == "finish")
    assert "replay stops here on lap three" in fin.facts and "running second" in fin.facts
    assert "sixth of six" in fin.facts and "chequered" not in fin.facts
    assert not [s for s in sc if s.kind in ("overtake", "battle") and s.t > fin.t]


def test_status_updates_come_even_when_the_start_was_not_seen():
    # frozen data through the start (no start scene), then a long quiet stretch: status updates still fill it
    log = [(t, TelemetryFrame("T", "L", [car(0, "Sam Driver", 2, laps=0 if t < 120 else 1 if t < 220 else 2,
                                            kmh=150.0 if t > 60 else 0.0),
                                        car(1, "Alex Fast", 1, laps=0 if t < 120 else 1 if t < 220 else 2)]))
           for t in range(0, 600)]
    sc = rc.build_scenes(log, "Sam Driver", 0.0, 600.0, track="T", car="C", field=2)
    assert not [s for s in sc if s.kind == "start"]
    assert [s for s in sc if s.kind == "status"]
