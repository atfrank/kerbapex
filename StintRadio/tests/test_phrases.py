"""The phrase bank: enough ways, the facts kept, nothing back too soon, also over a restart; and less said about what is known."""
import re
import string

import pytest

from stintradio import briefing as BR
from stintradio import laps as LP
from stintradio.engineer import Engineer, Msg, first_name
from stintradio.phrases import BANK, CALLS
from stintradio.racewatch import RaceWatch
from stintradio.recall import Recall
from stintradio.wording import Wording


def _facts(way):
    return {f for _, f, _, _ in string.Formatter().parse(way) if f}


@pytest.mark.parametrize("key", BANK)
def test_every_way_of_a_call_says_the_same_facts(key):
    ways = BANK[key]
    assert len(set(ways)) == len(ways) >= 4
    must = set.intersection(*map(_facts, ways))
    assert all(_facts(w) - must <= {"gear"} for w in ways), [w for w in ways if _facts(w) != must]
    if not key.startswith(("try_", "plan_start", "brief_where")):
        assert all(w[-1] in ".!?" for w in ways)


@pytest.mark.parametrize("pattern,more", CALLS, ids=[p[:25] for p, _ in CALLS])
def test_every_way_of_a_finished_call_fits_its_pattern(pattern, more):
    n = re.compile(pattern).groups
    assert len(set(more)) == len(more)
    assert all(int(f) < n for w in more for f in _facts(w))


def test_the_calls_heard_most_have_the_most_ways():
    assert len(BANK["behind"]) >= 20 and len(BANK["lap_off"]) >= 12 and len(BANK["plan_start"]) >= 20
    assert sum(len(w) for w in BANK.values()) + sum(len(w) + 1 for _, w in CALLS) > 550


def test_nothing_comes_back_before_all_are_used_also_over_a_restart(tmp_path):
    f, n = tmp_path / "used.json", len(BANK["behind"])
    said = []
    for k in range(4 * n):
        if k % 5 == 0:
            w = Wording(k, path=f)                         # a restart
        said.append(w.say("behind", who="Robin"))
    assert all(len(set(said[k:k + n])) == n for k in range(0, 4 * n, n)) and all(a != b for a, b in zip(said, said[1:]))
    f.write_text("{broken", encoding="utf-8")
    assert Wording(1, path=f).say("behind", who="Robin")


def test_calls_in_a_row_begin_differently():
    w = Wording(4)
    for k in ("lap_off", "lap_gain", "behind", "lap_off", "behind"):
        w.say(k, lt="one forty flat", d="two tenths", who="Robin")
    begun = [b for b in w.begun if b]                       # those that begin with a fact have no opening of their own
    assert begun and len(set(begun)) == len(begun)


def _eng(**k):
    return Engineer(plan_mode=True, book=Wording(5), seed=2, **k)


def test_lap_times_are_compared_in_turns_and_stay_true():
    e, out = _eng(), []
    for t in (100.0, 99.0, 98.5, 99.5, 99.5):
        out.append(next(m.text for m in e.lap_done(t, 95.0, "fastest", 90.0, []) if m.kind == "lap"))
    assert "fastest lap" in out[0] and "five seconds" in out[0].lower()
    assert "fastest lap" not in out[1] and "one second" in out[1].lower()      # better than the lap before
    assert "fastest lap" in out[2] and "fastest lap" not in out[3]


def test_place_and_gaps():
    e = _eng()
    e.race(0.0, 5, 9.0, 4.0, 0.3, "Robin Lee", "casey")
    text = e.race(200.0, 5, 6.0, 4.0, 0.3, "Robin Lee", "casey")[0].text
    assert "P5" in text and "Robin" in text and "ix point zero" in text and "Casey" in text and "our point zero" in text
    assert not re.search("taking|string|reach", text)                          # six seconds is not close
    assert first_name("casey") == "Casey"


def test_the_name_is_not_in_front_of_everything_and_rivals_keep_their_capital():
    e = _eng(driver="Alex")
    e._rivals.add("Robin")
    said = [e.address(Msg("Robin is in your mirrors.", kind="gap")).text for _ in range(60)]
    named = [i for i, t in enumerate(said) if t.startswith("Alex, ")]
    assert named and all(b - a > e.NAME_EVERY for a, b in zip(named, named[1:])) and all("Robin" in t for t in said)


def test_what_stays_the_same_is_heard_less_and_less():
    r, heard = Recall(grow=True), []
    for lap in range(1, 30):
        if r.due(1, lap, 500.0, tol=50.0):
            r.note(1, lap, 500.0)
            heard.append(lap)
    assert heard == [1, 4, 10, 22] and r.due(1, 23, 900.0, tol=50.0)            # the corner moved: news


def test_an_equal_class_is_not_traffic():
    fast = RaceWatch._really_faster
    me = {"place": 10, "laps": 3}
    cars = lambda mine, theirs: [{"cls": "A", "best": mine}, {"cls": "B", "best": theirs}]
    them = {"place": 4, "laps": 3}
    assert not fast(cars(100.0, 99.5), me, them, "a", "b") and fast(cars(100.0, 92.0), me, them, "a", "b")
    assert fast(cars(100.0, 99.5), me, {"place": 4, "laps": 5}, "a", "b")       # lapping us
    assert fast([], me, them, "a", "b") and not fast([], me, {"place": 12, "laps": 3}, "a", "b")


def test_a_briefing_does_not_go_through_the_same_corners_again():
    ptrs = [{"key": 1, "name": "turn one", "habit": "wide", "loss": 0.3}]
    first, again = (BR.briefing("practice", 90.0, None, ptrs, 9, book=Wording(1), known=k).text for k in (False, True))
    assert "turn one" in first and "wide" in first and "wide" not in again and "one thirty flat" in again
