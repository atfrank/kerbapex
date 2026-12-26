"""The braking guide on the overlay: which braking point is next, the metres counted down between readings, BRAKE NOW when the
car reaches it, the turn number, and switching it by setting and by radio without touching the spoken calls."""
import sys
import threading
import time
from types import SimpleNamespace as NS

import pytest

from stintradio import ask, brakeguide as bg, overlay_scene as sc
from stintradio.config import LiveSettings
from stintradio.overlay_window import MAX_H, MAX_W, MIN_H, MIN_W, SHAPES
from stintradio.service import LiveService

LEN = 3000.0


def corner(n, brake, apex, look="medium left", gear=3):
    return NS(n=n, brake=brake, apex=apex, look=look, gear=gear, name=f"turn {n}")


CORNERS = [corner(1, 500.0, 600.0), corner(2, None, 1500.0), corner(3, 2950.0, 40.0)]


def _svc(tmp_path, dist=400.0, speed=180.0, **cfg):
    svc = LiveService(str(tmp_path))
    svc.cfg = LiveSettings(**cfg)
    svc.coach, svc.status = NS(corners=CORNERS), "driving"
    svc.sample = NS(dist=dist, speed=speed, track_len=LEN, lap=1)
    return svc


def _near(dist, corners=CORNERS, lap=LEN):
    got = bg.next_brake(corners, dist, lap)
    return got and (got[0].n, got[1])


# ---- which braking point ----------------------------------------------------------------------------------------------

def test_the_next_braking_point_and_the_one_just_reached():
    assert _near(400.0) == (1, 100.0)
    assert _near(500.0) == (1, 0.0) and _near(530.0) == (1, -30.0)                # reached: the cue stays a moment
    assert _near(565.0) == (3, 2385.0)                                            # then the next one; turn two is taken without braking
    assert _near(2990.0) == (3, -40.0) and _near(0.0) == (3, -50.0)               # over the start line
    assert _near(20.0) == (1, 480.0)
    assert bg.next_brake([CORNERS[1]], 10.0, LEN) is None and bg.next_brake([], 10.0) is None


def test_corners_close_together_and_a_track_of_unknown_length():
    close = [corner(1, 500.0, 530.0), corner(2, 540.0, 600.0)]
    assert _near(520.0, close) == (1, -20.0)
    assert _near(535.0, close) == (2, 5.0)                                        # past the first apex: its cue is over
    assert _near(545.0, close) == (2, -5.0)
    assert _near(700.0, close, 0.0) is None and _near(100.0, close, 0.0) == (1, 400.0)


# ---- the service -------------------------------------------------------------------------------------------------------

def test_the_view_says_turn_metres_and_speed(tmp_path):
    assert bg.view(_svc(tmp_path)) == {"on": True, "n": 1, "ahead": 100.0, "v": 50.0, "look": "medium left", "gear": 3, "mark": ""}


def test_nothing_to_count_down_to(tmp_path):
    assert bg.view(_svc(tmp_path, brake_guide=False)) == {"on": False}
    assert bg.view(_svc(tmp_path, speed=40.0)) == {"on": True}
    for change in ({"sample": None}, {"coach": None}, {"status": "stopped"}):
        svc = _svc(tmp_path)
        svc.__dict__.update(change)
        assert bg.view(svc) == {"on": True}, change
    svc = _svc(tmp_path)
    svc.sessions.in_pits, svc._info = True, {"type": 2}
    assert bg.view(svc) == {"on": True}


def test_it_does_not_wait_for_the_coachs_lock(tmp_path):
    svc, got = _svc(tmp_path), []
    with svc.lock:
        t = threading.Thread(target=lambda: got.append(bg.view(svc)), daemon=True)
        t.start()
        t.join(2)
    assert got and got[0]["n"] == 1


def test_the_trackside_cue_the_engineer_calls_is_shown_too_and_a_fault_in_it_is_harmless(tmp_path):
    svc = _svc(tmp_path)
    svc._brake_mark = lambda s, c: "just after the hundred board"
    assert bg.view(svc)["mark"] == "just after the hundred board"
    svc._brake_mark = lambda s, c: 1 / 0
    assert bg.view(svc)["mark"] == "" and bg.view(svc)["n"] == 1


def test_the_api_answers_without_a_game(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from fastapi.testclient import TestClient
    from stintradio.config import Settings
    from stintradio.server import create_app
    assert TestClient(create_app(Settings())).get("/api/brake").json() == {"on": False}


# ---- on the radio ------------------------------------------------------------------------------------------------------

def test_what_switches_it():
    for t in ("Hide the braking guide", "turn off the brake guide please", "stop showing the braking points", "turn the braking guide off",
              "don't show the braking points on the overlay", "Don’t show the braking guide", "do not turn on the braking guide",
              "hide the braking markers"):
        assert bg.parse(t) is False, t
    for t in ("Show the braking guide", "show me the braking points on the overlay", "turn the braking point guide back on",
              "Bring back the brake markers", "Show a visual braking point guide on the overlay for each corner"):
        assert bg.parse(t) is True, t


@pytest.mark.parametrize("text", [
    "where is my braking point for turn three", "show me my braking points compared with the leader", "how are my brakes",
    "turn off the braking countdown", "am I missing my braking points", "don't hide the braking guide",
    "stop calling the braking points", "call the braking points", "no more braking points", "turn off the braking points",
    "turn on the braking markers", "stop calling the braking markers",
    "turn three, brake at the bridge", "stop coaching", "stop calling the turns", ""])
def test_the_spoken_calls_and_questions_are_left_to_the_others(text):
    assert bg.parse(text) is None


def _ask(tmp_path, svc, text):
    d = tmp_path / "clip"
    d.mkdir()
    (d / "ask.wav").write_bytes(b"x")
    return ask.handle(d / "ask.wav", svc, "k", client=None, post=lambda *a: b'{"text": "%s"}' % text.encode())


def test_the_radio_switch_overrides_the_setting_without_claude_and_leaves_the_calls_alone(tmp_path):
    svc = _svc(tmp_path)
    out = _ask(tmp_path, svc, "Hide the braking guide")
    assert out.reply == "Copy, braking guide off." and out.command is None        # a command would also switch the coaching
    assert bg.view(svc) == {"on": False} and svc.coaching and svc.turn_calls_on is None
    svc.cfg.brake_guide = False
    assert "restart the overlay" in _ask(tmp_path, svc, "Show the braking guide").reply       # no window has asked for it
    svc.brake_guide_asked = time.monotonic()
    assert _ask(tmp_path, svc, "Show the braking guide").reply == "Copy, braking guide on."
    assert bg.view(svc)["n"] == 1
    svc.coach = None
    assert "reference lap" in _ask(tmp_path, svc, "Show the braking guide").reply
    assert _ask(tmp_path, svc, "stop calling the turns").command == "turns_off" and bg.is_on(svc)


def test_the_engineer_knows_whether_it_is_on(tmp_path):
    svc = _svc(tmp_path)
    svc.sample, svc.coach = NS(track="T", car="C", lap=1, speed=180.0, gear=4, last_lap=-1, best_lap=-1, rpm=0, throttle=0, brake=0, steer=0.0), None
    assert "BRAKING GUIDE" in ask.facts(svc) and "'hide the braking guide'" in ask.facts(svc)
    assert "No overlay window" in ask.facts(svc)
    svc.brake_guide_on, svc.brake_guide_asked = False, time.monotonic()
    assert "'show the braking guide'" in ask.facts(svc) and "No overlay window" not in ask.facts(svc)
    svc.sample = None
    assert ask.facts(svc).startswith("No live data")


# ---- counting down on the overlay --------------------------------------------------------------------------------------

def reading(ahead, n=5, v=50.0, mark=""):
    return {"on": True, "n": n, "ahead": ahead, "v": v, "look": "medium left", "gear": 3, "mark": mark}


def test_counts_down_between_readings_and_cues_at_the_point():
    c = bg.Countdown()
    assert c.now(0.0) is None
    c.reading(reading(20.0), 10.0)
    g = c.now(10.2)
    assert g["n"] == 5 and g["ahead"] == pytest.approx(10.0) and not g["now"]
    assert not c.now(10.39)["now"] and c.now(10.41)["now"]                        # at the braking point itself, not at the next reading
    c.reading(reading(-5.0), 10.5)
    assert c.now(10.5)["now"]
    c.reading(reading(3.0), 10.6)                                                 # the distance steps back a little: the cue stays
    assert c.now(10.6)["now"]
    c.reading(reading(250.0, n=6), 10.7)
    assert c.now(10.7)["n"] == 6 and not c.now(10.7)["now"]


def test_far_off_or_old_readings_show_nothing():
    c = bg.Countdown()
    c.reading(reading(bg.LIT_M + 50), 0.0)
    assert c.now(0.0) is None
    c.reading(reading(200.0), 1.0)
    c.reading(None, 1.1)                                                          # one missed answer: it counts on
    assert c.now(1.2)["ahead"] == pytest.approx(190.0)
    assert c.now(1.0 + bg.OLD_S + 0.1) is None                                    # no answers: no made-up cue
    c.reading(reading(200.0), 3.0)
    c.reading({"on": False}, 3.1)
    assert c.now(3.1) is None


def test_a_paused_game_does_not_count_down_to_a_false_cue():
    c = bg.Countdown()
    for i in range(20):
        c.reading(reading(3.0), i * 0.1)
    assert c.now(1.99)["ahead"] == 3.0 and not c.now(1.99)["now"]


def test_a_whole_approach_never_cues_early_or_late():
    """The car at 250 km/h, asked as the overlay asks: every frame's number is right to a metre, the cue within one frame."""
    v, c, ask_at, seen = 69.4, bg.Countdown(), 0.0, []
    for i in range(260):
        t = i / 30
        true = 500.0 - v * t
        if t >= ask_at:
            c.reading(reading(true, v=v), t)
            ask_at = t + c.wait()
        g = c.now(t)
        if g:
            seen.append(true)
            assert g["now"] == (true <= 0) and g["ahead"] == pytest.approx(max(0.0, true), abs=1.0)
    assert 295 < seen[0] <= bg.LIT_M


def test_the_number_is_readable_and_never_zero_early():
    assert [sc.guide_metres(a) for a in (300.0, 241.0, 101.0, 100.0, 52.0, 5.0, 0.4, 0.0)] == [300, 250, 110, 100, 55, 5, 5, 5]


SIZES = [(s[1], s[2]) for s in SHAPES] + [(MIN_W, MIN_H), (MAX_W, MAX_H), (640, 420), (MIN_W, MAX_H), (MAX_W, MIN_H)]


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("w,h", SIZES)
def test_drawn_in_the_next_turns_place_at_every_size(w, h, theme):
    m = sc.Model()                                                                # no map drawn yet: the guide does not need one
    lay = sc.layout(w, h)
    box = lay["next"]
    if box[3] <= 4:
        pytest.skip("no room for the next turn in this shape")
    for ahead, want in ((120.0, "TURN 5 · 120 m"), (-1.0, "T5 BRAKE NOW")):
        m.countdown.reading(reading(ahead, mark="just before the three hundred board"), 1.0)
        m.step(0.03, 1.0)
        items = sc.dynamic_items(m, w, h, theme)
        text = next(i for i in items if i[0] == "text" and i[1] == want)
        assert len(want) * text[6] * sc.CHAR_W <= box[2] + 0.01
        if ahead > 0 and box[3] >= lay["u"] * 6:                                  # what is called on the radio, on screen as well
            assert any(i[0] == "text" and i[1] == "brake just before the three hundred board" for i in items)
        for i in sc.guide_items(box, m.guide, sc.THEMES[theme], lay["u"]):
            x, y, bw, bh = i[1:5] if i[0] == "rect" else i[2:6]
            assert x >= box[0] - 0.01 and y >= box[1] - 0.01 and x + bw <= box[0] + box[2] + 0.01 and y + bh <= box[1] + box[3] + 0.01
    assert sc.contrast(sc.ink_on(sc.KERB), sc.KERB) >= 4.5


def test_it_replaces_the_next_turn_line_and_gives_it_back():
    zone = {"from": 500.0, "to": 700.0, "n": 1, "name": "Turn 1"}
    m = sc.Model()
    m.set_track({"id": "t", "source": "lap", "from": 0.0, "to": 3000.0, "closed": True, "zones": [zone],
                 "pts": [[0, 0], [500, 0], [500, 500], [0, 500]]})
    m.apply({"track": "T", "map": {"id": "t", "dist": 400.0, "cars": []}}, 0.0)
    texts = lambda: [i[1] for i in sc.dynamic_items(m, 640, 420, "dark") if i[0] == "text"]
    plain = texts()
    assert "TURN 1 · 100 m" in plain
    m.countdown.reading(reading(90.0, n=1), 0.0)
    m.step(0.0, 0.0)
    assert [t for t in texts() if t.startswith("TURN")] == ["TURN 1 · 90 m"] and "medium left · 3rd gear" in texts()
    m.missed = sc.STALE_AFTER + 1
    assert "TURN 1 · 90 m" not in texts()                                         # the feed has stopped: no countdown from old data
    m.missed, m.guide = 0, None
    assert texts() == plain


@pytest.mark.skipif(sys.platform != "win32", reason="GDI+ is Windows-only")
@pytest.mark.parametrize("w,h", [(640, 420), (760, 360), (520, 520), (380, 640), (MIN_W, MIN_H)])
@pytest.mark.parametrize("n", [3, 12])
def test_the_words_are_not_cut_off(w, h, n):
    """In real pixels: the same words in a box with room to spare on the right reach no further than in their own box."""
    from stintradio.overlay_gdip import Canvas
    box = sc.layout(w, h)["next"]
    if box[3] <= 4:
        pytest.skip("no room for the next turn in this shape")
    for now, ahead in ((True, 0.0), (False, 300.0)):
        g = {"n": n, "ahead": ahead, "now": now, "look": "", "gear": None, "mark": "just before the three hundred board"}
        for item in [i for i in sc.guide_items((0, 0, box[2], box[3]), g, sc.THEMES["dark"], sc.layout(w, h)["u"]) if i[0] == "text"]:
            inked = []
            for extra in (0, 400):
                c = Canvas(int(box[2]) + 402, int(box[3]) + 2)
                try:
                    c.draw([item[:4] + (item[4] + extra,) + item[5:8] + ("left",) + item[9:]])
                    px = c.pixels()
                    inked.append(sum(1 for i in range(3, len(px), 4) if px[i]))
                finally:
                    c.close()
            assert inked[0] == inked[1] > 0, (item[1], inked)


@pytest.mark.skipif(sys.platform != "win32", reason="the native overlay is Windows-only")
def test_the_feed_asks_often_only_near_a_braking_point_and_survives_a_fault():
    from stintradio.overlay_native import Feed
    m = sc.Model()
    feed = Feed("http://x", m, threading.Lock())
    answer = [reading(100.0)]
    feed.call = lambda path, body=None, timeout=3.0: answer[0] if path == "/api/brake" else None
    assert feed.brake_tick() == bg.POLL_S and m.countdown.last["n"] == 5
    for other in (reading(900.0), {"on": False}, None):                           # far off, switched off, an older StintRadio
        answer[0] = other
        assert feed.brake_tick() == bg.IDLE_S
    answer[0] = {"n": 1}                                                          # nonsense
    assert feed.brake_tick() == 1.0
