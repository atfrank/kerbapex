"""The commentary must not sound canned: varied timing and lengths, no stock phrases, nothing said again from the last videos."""
import json
import random
from types import SimpleNamespace

from driverdirector import commentary as cm
from driverdirector import raceroom_commentary as rc
from driverdirector import tts
from driverdirector.config import CommentarySettings
from driverdirector.raceroom_telemetry import DriverTelemetry, TelemetryFrame
from driverdirector.speech import say_name

FIRST = "Alex Sam Kim Robin Jo Max Lee Chris Pat Ray Toni Nico Luca Mika Sasha Dana Rene Kai Noa Uli Andi Jan Bo Eli".split()
LAST = ("Hartley Reyes Ortega Lund Weber Rossi Novak Silva Dubois Hansen Kowalski Moreau Berg Costa Fischer Olsen Marin Keller "
        "Santos Vidal Brandt Laine Nagy Duarte").split()
NAMES = [f"{a} {b}" for a, b in zip(FIRST, LAST)]


def simulated_race(seed=3, cars=24, me=15, laps=10, length=4200.0):
    """A whole race once a second: every car has its own pace, drifting from lap to lap. The driver starts near the back and is
    quick. Twenty seconds on the grid first, and the cars roll on after the flag."""
    rng = random.Random(seed)
    pace = [length / 100.0 * (1.0 - 0.0016 * i + rng.uniform(-0.006, 0.006)) for i in range(cars)]
    pace[me] = length / 100.0 * 0.999
    pos = [-9.0 * i for i in range(cars)]
    best, lap_at, last = [-1.0] * cars, [20.0] * cars, [-1.0] * cars
    done, form, log = [0] * cars, [1.0] * cars, []
    for t in range(0, 1200):
        if t >= 20:
            for i in range(cars):
                pos[i] += pace[i] * form[i] * min(1.0, (t - 19) / 8.0)
                if int(max(0.0, pos[i]) // length) > done[i]:
                    done[i] += 1
                    last[i], lap_at[i] = t - lap_at[i], float(t)
                    best[i] = last[i] if best[i] < 0 else min(best[i], last[i])
                    form[i] = rng.uniform(0.99, 1.008)
        order = sorted(range(cars), key=lambda i: -pos[i])
        drivers = []
        for n, i in enumerate(order):
            front = (pos[order[n - 1]] - pos[i]) / 42.0 if n else -1.0
            back = (pos[i] - pos[order[n + 1]]) / 42.0 if n + 1 < cars else -1.0
            p = max(0.0, pos[i])
            drivers.append(DriverTelemetry(i, NAMES[i], n + 1, n + 1, p % length, (p % length) / length, 0, 0, 0, 1, done[i], True,
                                           [-1, -1, last[i]], [-1, -1, best[i]], front, back, False, 0,
                                           pace[i] if t >= 28 else 0.0, 0, 1 if done[i] >= laps else 0))
        log.append((float(t), TelemetryFrame("T", "L", drivers)))
        if done[me] >= laps and t - lap_at[me] > 20:
            break
    return log, NAMES[me]


def planned(seed=3):
    log, me = simulated_race(seed)
    return rc.build_scenes(log, me, 0.0, log[-1][0], track="Circuit Zandvoort - Modern", car="Tatuus F4", field=24)


def test_a_race_is_not_told_on_a_fixed_beat_or_at_one_length():
    for seed in (1, 2, 3, 4):
        sc = planned(seed)
        gaps = [round(b.t - a.t) for a, b in zip(sc, sc[1:])]
        assert len(sc) >= 10 and len(set(gaps)) > len(gaps) * 0.6
        assert len({s.want for s in sc}) >= 3
        assert not any(a.want == b.want == c.want for a, b, c in zip(sc, sc[1:], sc[2:]) if c.kind not in ("finish", "lastlap"))
        assert sc[-1].kind == "finish" and "Modern" not in sc[0].facts
        assert planned(seed) == sc                          # the same race is always planned the same way


def test_quiet_moments_are_about_different_things():
    log, me = simulated_race(2)
    pts = [(t, fr, fr.by_name(me)) for t, fr in log]
    f, rng = rc._Field(pts, 16, me, 20.0), random.Random(1)
    got = [f.something(t, rng) for t in (200.0, 300.0, 400.0, 500.0, 600.0)]
    assert len({a for a, _ in got}) >= 4 and all(facts for _, facts in got)


def test_place_changes_are_never_lost_from_the_story():
    """Following only what the lines are told, a listener always knows the place: a change without a line is caught up later."""
    import re
    words = {rc._place(n): n for n in range(1, 25)}
    for seed in range(1, 9):
        log, me = simulated_race(seed)
        told = 16
        for s in rc.build_scenes(log, me, 0.0, log[-1][0], track="T", car="C", field=24):
            jumps = re.findall(r"(?:moves up|drops|gone) from ([a-z-]+) to ([a-z-]+)", s.facts)
            jumps = jumps[-1:] + jumps[:-1] if s.kind == "overtake" and "Not mentioned yet" in s.facts else jumps
            for a, b in jumps:
                assert words[a] == told, (seed, s)
                told = words[b]


def test_a_place_in_every_line_is_too_many():
    sc = [cm.Scene(i, i * 20.0, 14.0, "overtake", "Sam passes Bo.", 1, "short") for i in range(4)]
    said = {0: "Sam is fifth now.", 1: "Bo falls behind, fourth.", 2: "Third for the red car.", 3: "Clear road at last."}
    assert [e for e in cm.style_errors(said, sc) if "scene 2" in e and "place" in e]
    assert not [e for e in cm.style_errors({**said, 1: "Bo has no reply."}, sc) if "place named" in e]


def _scenes(n=3, excite=1):
    return [cm.Scene(i, i * 20.0, 14.0, "overtake", "Sam Driver passes Bo Other for fifth.", excite, "medium") for i in range(n)]


def test_stock_phrases_reused_wording_and_like_openings_are_caught():
    sc = _scenes()
    e = cm.style_errors({0: "Heart in mouth stuff from Sam.", 1: "Bo saw that coming half a mile away.",
                         2: "Bo saw nothing coming half a mile away."}, sc)
    assert any("worn-out" in x and "scene 0" in x for x in e)
    assert any("scene 2" in x and "already begins" in x for x in e)
    assert any("scene 2" in x and "already used" in x for x in cm.style_errors(
        {1: "Bo left the garden gate wide open.", 2: "So the garden gate wide open again."}, sc))
    assert any("already used" in x for x in cm.style_errors({0: "Sam simply strolls through the garden gate."}, sc,
                                                            ["Alex strolls through the garden gate"]))
    assert cm.style_errors({0: "Fifth for Sam.", 1: "Bo has an answer to find."}, sc, ["Welcome back, everyone."]) == []


def test_exclamation_marks_belong_to_the_big_moments():
    calm, big = _scenes(1, 0), _scenes(1, 2)
    assert cm.style_errors({0: "Fifth for Sam!"}, calm) and not cm.style_errors({0: "Fifth! For Sam!"}, big)


def test_the_length_asked_for_is_the_word_budget():
    s = cm.Scene(0, 0.0, 14.0, "overtake", "x", 1, "snap")
    assert cm.word_budget(s, CommentarySettings()) == 8
    assert any("too long" in e for e in cm.style_errors({0: "word " * 12}, [s]))
    assert cm.validate({0: "word " * 12}, [s], CommentarySettings()) == []       # it still fits the time: never dropped for it
    assert cm.word_budget(cm.Scene(0, 0.0, 14.0, "status", "x"), CommentarySettings()) == 36


def _client(*answers):
    seen = []

    def create(**kw):
        seen.append(kw["messages"][-1]["content"])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(answers[min(len(seen), len(answers)) - 1]))])
    return SimpleNamespace(messages=SimpleNamespace(create=create)), seen


def test_only_the_stale_lines_are_rewritten_and_a_rewrite_never_breaks_the_facts():
    sc = _scenes(2)
    client, seen = _client([{"id": 0, "text": "Fifth for Sam."}, {"id": 1, "text": "Heart in mouth for Bo."}],
                           [{"id": 1, "text": "Bo is 9.9 seconds back."}], [{"id": 1, "text": "Bo will want that one back."}])
    lines = cm.generate_script(sc, CommentarySettings(), client=client, recent=[], mood="be dry")
    assert lines == {0: "Fifth for Sam.", 1: "Bo will want that one back."}
    assert "be dry" in seen[0] and "scene 1" in seen[1] and "scene 0" not in seen[1]
    stubborn, seen = _client([{"id": 0, "text": "Fifth for Sam."}, {"id": 1, "text": "Heart in mouth for Bo."}])
    assert len(cm.generate_script(sc, CommentarySettings(), client=stubborn, recent=[])) == 2     # style never costs a line


def test_the_writer_sees_what_the_last_videos_said(tmp_path):
    for n in range(6):
        d = tmp_path / f"v{n}"
        d.mkdir()
        (d / "script.json").write_text(json.dumps({"scenes": [], "lines": {"1": f"line of video {n}"}}), encoding="utf-8")
        import os
        os.utime(d / "script.json", (1000 + n, 1000 + n))
    said, take = rc.recent_lines(tmp_path, tmp_path / "v5")
    assert said == [f"line of video {n}" for n in (1, 2, 3, 4)] and take == 5
    assert "line of video 4" in cm.build_prompt(_scenes(), CommentarySettings(), said)
    assert len({rc.mood_for(n) for n in range(60)}) == 60


def test_the_telemetry_is_kept_and_plans_the_same_scenes(tmp_path):
    log, me = simulated_race()
    about = dict(driver=me, video_start=0.0, video_len=log[-1][0], track="T", car="C", field=24, earlier=[("T", "C", 4, 20, 1)], day=2)
    rc.save_log(log, tmp_path, **about)
    back, again = rc.load_log(tmp_path)
    assert rc.build_scenes(back, **again) == rc.build_scenes(log, **about)


def test_names_are_spoken_not_spelled():
    assert [say_name(n) for n in ("MAX ONE", "rafa cruz", "Der Timinat0r", "JL Mag", "Asike NAH", "Abdul-Samad Ajibodu")] == [
        "Max One", "Rafa Cruz", "Der Timinator", "JL Mag", "Asike NAH", "Abdul-Samad Ajibodu"]


def test_lines_are_not_all_acted_alike():
    d = [tts._delivery(tts.Line(i, "x", 0), 0.5, 0.5)["exaggeration"] for i in range(6)]
    assert all(a != b for a, b in zip(d, d[1:]))
    assert tts._delivery(tts.Line(0, "x", 2), 0.9, 0.5)["cfg_weight"] < tts._delivery(tts.Line(0, "x", 0), 0.5, 0.5)["cfg_weight"]
