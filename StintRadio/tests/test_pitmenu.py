"""The pit plan by radio: parsing what the driver says, fuel worked out from laps / to the end / full, the plan kept and
changed piece by piece, RaceRoom's menu ticks read back against it, a (fake) verified writer's read-back, and that
nothing is sent to the game when there is no writer."""
from types import SimpleNamespace

from stintradio import ask
from stintradio import pitmenu as P


def _snap(fuel=20.0, cap=100.0, lap=10, menu=None):
    s = {"fuel": fuel, "fuel_cap": cap, "lap": lap, "me": {"laps": lap - 1}}
    if menu is not None:
        s["pit_menu"] = menu
    return s


class _Watch:
    def __init__(self, use=3.0, togo=20.0):
        self.use, self.togo = use, togo

    def per_lap(self):
        return self.use

    def laps_to_go(self, snap):
        return self.togo


def _svc(snap=None, watch=None, writer=None):
    return SimpleNamespace(snap=snap if snap is not None else _snap(), watch=watch or _Watch(), pit_plan=None,
                           pit_writer=writer)


def test_parse_litres_compound_and_tyres():
    p = P.parse("Set the next stop to forty five litres, mediums, all four")
    assert p.fuel_how == "litres" and p.fuel_l == 45
    assert p.compound == "medium" and p.wheels == ("FL", "FR", "RL", "RR")
    p = P.parse("box this time, 30 litres and fronts only")
    assert p.fuel_l == 30 and p.wheels == ("FL", "FR") and p.compound == ""


def test_parse_fuel_forms_tyres_and_strategy():
    assert P.parse("change the pit stop: fuel to the end").fuel_how == "end"
    assert P.parse("at the stop fill it up").fuel_how == "full"
    p = P.parse("pit stop, fuel for twelve laps, no tyres")
    assert p.fuel_how == "laps" and p.fuel_laps == 12 and p.wheels == ()
    p = P.parse("pit stop, no fuel, put softs on")
    assert p.fuel_how == "none" and p.fuel_l == 0 and p.compound == "soft" and p.wheels == ("FL", "FR", "RL", "RR")
    p = P.parse("we'll box on lap 32, plan two stops")
    assert p.box_lap == 32 and p.stops == 2
    assert P.parse("change the stop to lefts only").wheels == ("FL", "RL")
    assert P.parse("pit menu wets").compound == "wet"


def test_not_a_pit_change():
    assert P.parse("how much fuel should we add at the stop?") is None     # a question: Claude answers it
    assert P.parse("what tyres should I take at the pit stop") is None
    assert P.parse("set the brake bias forward") is None                    # no pit word
    assert P.parse("box box") is None                                      # nothing to change
    assert P.parse("") is None


def test_read_back_requests():
    assert P.wants_read_back("read back the pit menu")
    assert P.wants_read_back("confirm the pit plan please")
    assert P.wants_read_back("what's in the pit menu")
    assert not P.wants_read_back("how is the fuel")


def test_resolve_laps_end_full_and_tank_limit():
    snap = _snap(fuel=20.0, cap=100.0, lap=10)
    assert P.resolve(P.PitPlan(fuel_laps=12, fuel_how="laps"), snap, 3.0, 20).fuel_l == 16      # 36 - 20
    assert P.resolve(P.PitPlan(fuel_how="end"), snap, 3.0, 20).fuel_l == 43                    # (20 + 1) * 3 - 20
    assert P.resolve(P.PitPlan(fuel_how="full"), snap, 3.0, 20).fuel_l == 80
    # boxing 5 laps from now: 15 litres burnt before the stop, 15 laps left
    p = P.resolve(P.PitPlan(fuel_how="end", box_lap=15), snap, 3.0, 20)
    assert p.fuel_l == 48 - 5                                                                  # (15 + 1) * 3 - 5
    big = P.resolve(P.PitPlan(fuel_l=150, fuel_how="litres"), snap, 3.0, 20)
    assert big.fuel_l == 80 and big.notes
    unknown = P.resolve(P.PitPlan(fuel_how="end"), snap, None, None)
    assert unknown.fuel_l is None and unknown.notes


def test_merge_keeps_what_is_not_said():
    a = P.parse("set the stop to 40 litres, mediums, all four")
    b = P.parse("change the stop to fronts only")
    m = a.merged(b)
    assert m.fuel_l == 40 and m.compound == "medium" and m.wheels == ("FL", "FR")


def test_raceroom_menu_read_back_and_differences():
    menu = [-1, -1, -1, 1, 0, 1, -1, -1, -1, -1, -1, -1]    # fuel ticked, fronts not, rears ticked
    plan = P.PitPlan(fuel_l=30, fuel_how="litres", wheels=("FL", "FR", "RL", "RR"))
    assert P.read_game_menu({"pit_menu": menu}) == {"fuel": True, "front": False, "rear": True}
    assert P.differences(plan, P.read_game_menu({"pit_menu": menu})) == ["front tyres not ticked"]
    assert P.read_game_menu({"pit_menu": [-1] * 12}) is None
    assert P.read_game_menu({}) is None                       # Le Mans Ultimate gives no menu


def test_confirm_without_writer_sends_nothing_and_says_so():
    plan = P.PitPlan(fuel_l=40, fuel_how="litres", compound="medium", wheels=("FL", "FR", "RL", "RR"))
    said = P.confirm(plan, _snap())
    assert "40 litres" in said and "mediums, all four" in said and "can't set the game's pit menu" in said
    ok = P.confirm(plan, _snap(menu=[-1, -1, -1, 1, 1, 1] + [-1] * 6))
    assert "matches" in ok


class _Writer:
    def __init__(self, back=None, fail=False):
        self.written, self.back, self.fail = [], back, fail

    def write(self, plan):
        if self.fail:
            raise RuntimeError("no answer")
        self.written.append(plan)

    def read(self):
        return self.back


def test_confirm_with_a_writer_checks_the_read_back():
    plan = P.PitPlan(fuel_l=40, fuel_how="litres", compound="medium", wheels=("FL", "FR", "RL", "RR"))
    good = _Writer({"fuel_l": 40.0, "compound": "medium", "wheels": ("FL", "FR", "RL", "RR")})
    assert P.confirm(plan, None, good).startswith("Pit menu set and checked") and good.written == [plan]
    bad = _Writer({"fuel_l": 25.0, "compound": "medium", "wheels": ("FL", "FR")})
    said = P.confirm(plan, None, bad)
    assert "fuel" in said and "tyres" in said and "different" in said
    assert "couldn't set" in P.confirm(plan, None, _Writer(fail=True))


def test_ask_pit_answer_keeps_the_plan_on_the_service():
    svc = _svc()
    a = ask.pit_answer(svc, "box on lap 15, fuel to the end, mediums")
    assert a is not None and "43 litres" in a.reply and svc.pit_plan.compound == "medium"
    a = ask.pit_answer(svc, "change the stop to hards")
    assert svc.pit_plan.compound == "hard" and svc.pit_plan.box_lap == 15
    back = ask.pit_answer(svc, "read back the pit plan")
    assert "hards" in back.reply and "lap 15" in back.reply
    assert ask.pit_answer(svc, "how is the gap behind") is None
    assert "PIT PLAN (set by the driver" in P.fact(svc.pit_plan)


def test_pit_answer_never_raises():
    svc = SimpleNamespace(snap="not a dict", watch=None, pit_plan=None, pit_writer=None)
    ask.pit_answer(svc, "set the stop to 40 litres")       # a bad snapshot: no exception reaches the radio
