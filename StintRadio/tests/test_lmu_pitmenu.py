"""Setting LMU's pit menu the way the game's own UI does: read the menu, post one entry with only currentSetting
changed, read it back."""
import copy

import pytest

from stintradio import pitmenu as PM


def entry(pmc, name, texts, cur=0):
    return {"PMC Value": pmc, "currentSetting": cur, "default": cur, "name": name, "settings": [{"text": t} for t in texts]}


MENU = [entry(2, "DAMAGE:", ["Do Not Repair", "Repair Body"]),
        entry(5, "DRIVER:", ["Driver One"]),
        entry(6, "VIRTUAL ENERGY:", [f"{i}%" for i in range(101)], 100),
        entry(7, "FUEL RATIO:", [f"{i / 100:.2f}" for i in range(1, 121)], 86),          # index 86 = 0.87
        entry(8, "TIRES:", ["No Change", "New Medium ", "New Wet ", "Mixed Tyres"]),
        *[entry(p, n, ["No Change", "New Medium ", "New Wet "]) for p, n in
          ((13, "FL TIRE:"), (14, "FR TIRE:"), (15, "RL TIRE:"), (16, "RR TIRE:"))]]


class FakeGame:
    def __init__(self, ignore_writes=False):
        self.menu, self.posts, self.ignore = copy.deepcopy(MENU), [], ignore_writes

    def __call__(self, url, body=None, timeout=3.0):
        if body is None:
            assert url.endswith("PitMenu/receivePitMenu")
            return copy.deepcopy(self.menu)
        assert url.endswith("PitMenu/loadPitMenu") and isinstance(body, list) and len(body) == 1
        new = body[0]
        old = next(e for e in self.menu if e["PMC Value"] == new["PMC Value"])
        assert {k: v for k, v in new.items() if k != "currentSetting"} == {k: v for k, v in old.items() if k != "currentSetting"}
        self.posts.append((new["PMC Value"], new["currentSetting"]))
        if not self.ignore:
            old["currentSetting"] = new["currentSetting"]


SNAP = {"tyre": "Medium", "car": {"ve": 0.40}}


def plan(text):
    return PM.parse(text)


def test_litres_become_an_energy_level_and_all_four_tyres():
    game = FakeGame()
    w = PM.LmuMenuWriter(lambda: SNAP, http=game)
    p = PM.resolve(plan("set the next stop to 26 litres, mediums, all four"), SNAP, None, None)
    msg = PM.confirm(p, SNAP, w)
    assert game.posts == [(6, 70), (8, 1)]                 # 40 % + 26 / 0.87 = 69.9 -> 70 %
    assert msg.startswith("Pit menu set and checked")


def test_fronts_only_sets_each_wheel():
    game = FakeGame()
    w = PM.LmuMenuWriter(lambda: SNAP, http=game)
    PM.confirm(PM.resolve(plan("box this lap, fronts only, wets"), SNAP, None, None), SNAP, w)
    assert game.posts == [(13, 2), (14, 2)]                 # rears already "No Change": nothing posted for them


def test_no_tyres_and_full_tank():
    game = FakeGame()
    game.menu[4]["currentSetting"] = 1
    w = PM.LmuMenuWriter(lambda: SNAP, http=game)
    PM.confirm(PM.resolve(plan("pit stop: fill it up, no tyres"), SNAP, None, None), SNAP, w)
    assert game.posts == [(8, 0)]                           # energy already 100 %


def test_a_write_the_game_ignores_is_reported():
    w = PM.LmuMenuWriter(lambda: SNAP, http=FakeGame(ignore_writes=True))
    msg = PM.confirm(PM.resolve(plan("set the next stop to mediums all four"), SNAP, None, None), SNAP, w)
    assert "reads back different on tyres" in msg


def test_the_game_not_answering_is_said_and_nothing_breaks():
    def down(url, body=None, timeout=3.0):
        raise OSError("connection refused")
    msg = PM.confirm(PM.resolve(plan("set the next stop to mediums all four"), SNAP, None, None), SNAP,
                     PM.LmuMenuWriter(lambda: SNAP, http=down))
    assert "couldn't set the pit menu" in msg


def test_an_index_outside_the_list_is_never_sent():
    game = FakeGame()
    w = PM.LmuMenuWriter(lambda: SNAP, http=game)
    with pytest.raises(ValueError):
        w._set(game.menu[0], 5)
    assert game.posts == []
