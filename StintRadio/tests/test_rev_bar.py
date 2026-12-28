"""The rev bar on the overlay, and how the voice says place numbers (made-up numbers throughout)."""
import math

from stintradio import overlay_scene as sc
from stintradio.radio import number_words, speakable

TH = sc.THEMES["dark"]
BOX = (0.0, 0.0, 400.0, 400.0)


def model(rev, track=None):
    m = sc.Model()
    m.rev = rev
    m.track = track or {"pts": [[math.cos(k / 400 * 6.28), math.sin(k / 400 * 6.28)] for k in range(400)], "closed": True,
                        "from": 0.0, "to": 4000.0, "zones": [], "turns": []}
    m.me = sc.Mover()
    m.me.shown = 100.0
    return m


def texts(items):
    return [it[1] for it in items if it[0] == "text"]


def test_no_reading_no_bar():
    assert sc.rev_items(model(None), BOX, 10.0, TH) == []


def test_below_the_shift_point_the_bar_is_green_and_shows_the_number():
    items = sc.rev_items(model({"rpm": 6200, "gear": 3, "shift": 7000, "max": 7600}), BOX, 10.0, TH)
    fills = [it for it in items if it[0] == "rect" and it[6] == TH["good"]]
    assert fills and any("6,200 rpm" in t and "G3" in t and "shift 7,000" in t for t in texts(items))


def test_close_to_the_shift_point_amber_and_at_it_red_with_shift_written():
    amber = sc.rev_items(model({"rpm": 6800, "gear": 3, "shift": 7000, "max": 7600}), BOX, 10.0, TH)
    assert any(it[0] == "rect" and it[6] == TH["warn"] for it in amber) and not any("SHIFT" in t for t in texts(amber))
    red = sc.rev_items(model({"rpm": 7050, "gear": 3, "shift": 7000, "max": 7600}), BOX, 10.0, TH)
    assert any(it[0] == "rect" and it[6] == TH["bad"] for it in red) and any(t.endswith("SHIFT") for t in texts(red))


def test_without_a_shift_point_there_is_no_tick_and_no_colour_change():
    items = sc.rev_items(model({"rpm": 7050, "gear": 3, "shift": None, "max": 7600}), BOX, 10.0, TH)
    assert not any(it[0] == "line" for it in items) and not any("SHIFT" in t for t in texts(items))


def test_the_bar_is_left_out_when_the_map_is_too_small():
    assert sc.rev_items(model({"rpm": 6000, "gear": 2, "shift": 7000, "max": 7000}), (0.0, 0.0, 200.0, 20.0), 10.0, TH) == []


def test_place_numbers_are_spoken_as_words():
    assert number_words(16) == "sixteen" and number_words(26) == "twenty-six" and number_words(9) == "nine"
    assert speakable("You're P18.") == "You're position eighteen."
    assert speakable("Position P1, P6 and P26.") == "position one, position six and position twenty-six."
    assert speakable("Pit 1 and PB") == "Pit 1 and PB"                      # only a P with a place number
    assert speakable("P16 at the moment.") == "position sixteen at the moment."
