"""The map's time-loss halo and yellow flag regions: the numbers behind them, and what the overlay draws (made-up laps)."""
import math

from stintradio import overlay_scene as sc
from stintradio import trackmap as T


def lap(seconds_at, length=4000.0, step=20.0):
    """Samples [dist, kmh, brake, thr, x, z, t, gear, rpm] for a lap where the car is at distance d at time seconds_at(d)."""
    out, d = [], 0.0
    while d <= length:
        out.append([d, 150.0, 0.0, 100.0, 1000 * math.cos(d / length * 6.28), 1000 * math.sin(d / length * 6.28), seconds_at(d), 5, 9000.0])
        d += step
    return out


def ref_at(d):                       # the reference: 100 s for the lap, the same pace all the way round
    return d / 4000.0 * 100.0


def test_a_lap_as_fast_as_the_reference_loses_nothing():
    prof = T.loss_profile(lap(lambda d: d / 4000 * 100), ref_at, 0.0, 4000.0, True)
    assert prof is not None and len(prof) == T.POINTS and max(abs(v) for v in prof) < 0.01


def test_time_lost_in_one_stretch_shows_there():
    extra = lambda d: d / 4000 * 100 + (0.5 if d >= 2000 else 0.0)       # half a second thrown away at 2000 m, nowhere else
    prof = T.loss_profile(lap(extra), ref_at, 0.0, 4000.0, True)
    hits = [k for k, v in enumerate(prof) if v > 0.4]                    # where the loss shows: 2000 m is step 200 of 400
    assert 6 <= len(hits) <= 10 and 199 <= min(hits) and max(hits) <= 210
    assert max(prof) < 0.6 and min(prof) > -0.05                          # no gain anywhere, and no more than was lost


def test_a_part_lap_that_does_not_cover_the_drawing_gives_nothing():
    assert T.loss_profile(lap(ref_at)[:50], ref_at, 0.0, 4000.0, True) is None


def test_the_halo_is_green_where_gained_and_red_where_lost():
    t = {"pts": [[math.cos(k / 400 * 6.28), math.sin(k / 400 * 6.28)] for k in range(400)], "closed": True,
         "from": 0.0, "to": 4000.0, "loss": [0.0] * 400}
    assert sc.loss_items(t, lambda p: (p[0] * 100, p[1] * 100)) == []        # nothing lost: no halo
    t["loss"] = [0.3 if 100 <= k < 200 else -0.3 if 200 <= k < 300 else 0.0 for k in range(400)]
    items = sc.loss_items(t, lambda p: (p[0] * 100, p[1] * 100))
    colours = [it[3][:3] for it in items]
    assert sc.LOSS[:3] in colours and sc.GAIN[:3] in colours
    assert all(len(it[1]) >= 2 for it in items)


def test_a_yellow_flag_draws_its_sector_only_while_it_is_out():
    t = {"pts": [[math.cos(k / 400 * 6.28), math.sin(k / 400 * 6.28)] for k in range(400)], "closed": True,
         "from": 0.0, "to": 4000.0, "sectors": [1300.0, 2700.0], "zones": [], "turns": []}
    m = sc.Model()
    m.track = t
    m.me = sc.Mover()
    m.me.shown = 500.0
    view = lambda p: (p[0] * 100, p[1] * 100)
    cars_free = [it for it in sc.map_items(m, (0, 0, 400, 400), view, 400, 10.0, {"ink": (255,) * 4, "halo": (0,) * 4, "good": (0,) * 4, "warn": (0,) * 4}) if it[0] == "line" and it[3] == sc.YELLOW]
    assert cars_free == []
    m.yellow = [False, True, False]
    lines = [it for it in sc.map_items(m, (0, 0, 400, 400), view, 400, 10.0, {"ink": (255,) * 4, "halo": (0,) * 4, "good": (0,) * 4, "warn": (0,) * 4}) if it[0] == "line" and it[3] == sc.YELLOW]
    assert len(lines) == 1 and len(lines[0][1]) == 13
    xs = [p[0] for p in lines[0][1]]
    assert min(xs) < max(xs)
