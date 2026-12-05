"""The next pit stop's plan, changed by radio: fuel to add, the tyre compound, which tyres to change and the stop
strategy (the lap to box, the number of stops). "Set the next stop to forty litres, mediums, all four", "fuel to the
end and fronts only", "box on lap 32", "read back the pit menu".

Recognised here, without Claude, so it is quick and always the same. The plan is kept on the service, read back on the
radio and given to the engineer as a fact.

Setting the game's own pit menu needs a writer that has been checked against the game (`MenuWriter`). None has been:
Le Mans Ultimate's pit menu sits behind its REST API, whose request bodies were never verified (a guessed body once
crashed the game), and RaceRoom's shared memory is read-only (its menu is changed by key presses, which the engineer
must not send while the driver races). So no writer is used and nothing is sent to the game: the engineer says the plan
back and asks the driver to set it on the menu. RaceRoom's memory does say which items of its pit menu are ticked
(fuel, front tyres, rear tyres: `pit_menu` in the snapshot, slots from RaceRoom's public shared-memory header), and that
is read back against the plan, so the driver hears what still differs."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Optional, Protocol

# RaceRoom's pit menu slots (the public r3e.h header, R3E_PIT_MENU_*): -1 not available, 0 not ticked, 1 ticked.
R3E_FUEL, R3E_FRONT, R3E_REAR = 3, 4, 5

COMPOUNDS = {"soft": "soft", "softs": "soft", "medium": "medium", "mediums": "medium", "hard": "hard", "hards": "hard",
             "wet": "wet", "wets": "wet", "rain": "wet", "rains": "wet", "full wets": "wet", "inter": "intermediate",
             "inters": "intermediate", "intermediate": "intermediate", "intermediates": "intermediate"}
WHEELS = {"all": ("FL", "FR", "RL", "RR"), "front": ("FL", "FR"), "rear": ("RL", "RR"), "left": ("FL", "RL"),
          "right": ("FR", "RR"), "none": ()}
SAY_WHEELS = {("FL", "FR", "RL", "RR"): "all four", ("FL", "FR"): "fronts only", ("RL", "RR"): "rears only",
              ("FL", "RL"): "lefts only", ("FR", "RR"): "rights only", (): "no tyres"}
NUM_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
             "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100}

PIT = re.compile(r"\b(pit|pits|pit ?menu|pit ?stop|stop|box|boxing)\b", re.I)
CHANGE = re.compile(r"\b(set|change|put|make|load|give|switch|want|plan|add|take|fit|go|going|swap|box|fill)\b", re.I)
QUESTION = re.compile(r"^\W*(how|what|should|shall|do|does|is|are|when|which|why|would|will)\b", re.I)
READ_BACK = re.compile(r"\b(read|confirm|check|repeat|say)\b.{0,25}\b(pit|stop|plan)\b"
                       r"|\bwhat('?s| is)\b.{0,15}\bpit ?(menu|plan)\b", re.I)


@dataclass
class PitPlan:
    fuel_l: Optional[float] = None       # litres to add (resolved)
    fuel_laps: Optional[float] = None    # "fuel for 10 laps": turned into litres by resolve()
    fuel_how: str = ""                   # "litres" | "laps" | "end" | "full" | "none"
    compound: str = ""                   # soft | medium | hard | intermediate | wet
    wheels: Optional[tuple] = None       # which tyres to change; None = not said
    box_lap: Optional[int] = None        # the lap to box on
    stops: Optional[int] = None          # stops planned to the flag
    notes: list = field(default_factory=list)   # what resolve() could not work out

    def empty(self) -> bool:
        return (self.fuel_how == "" and not self.compound and self.wheels is None and self.box_lap is None
                and self.stops is None)

    def merged(self, new: "PitPlan") -> "PitPlan":
        """This plan with what `new` says on top (a later call changes only what it names)."""
        p = PitPlan(self.fuel_l, self.fuel_laps, self.fuel_how, self.compound, self.wheels, self.box_lap, self.stops)
        if new.fuel_how:
            p.fuel_l, p.fuel_laps, p.fuel_how = new.fuel_l, new.fuel_laps, new.fuel_how
        if new.compound:
            p.compound = new.compound
        if new.wheels is not None:
            p.wheels = new.wheels
        if new.box_lap is not None:
            p.box_lap = new.box_lap
        if new.stops is not None:
            p.stops = new.stops
        return p

    def say(self) -> str:
        """The plan as it is said on the radio."""
        parts = []
        if self.fuel_how == "none" or (self.fuel_how and self.fuel_l == 0):
            parts.append("no fuel")
        elif self.fuel_l is not None:
            parts.append(f"{self.fuel_l:.0f} litres of fuel")
        elif self.fuel_how == "laps" and self.fuel_laps:
            parts.append(f"fuel for {self.fuel_laps:.0f} laps")
        elif self.fuel_how in ("end", "full"):
            parts.append("fuel to the end" if self.fuel_how == "end" else "a full tank")
        if self.wheels is not None:
            if self.wheels == ():
                parts.append("no tyres")
            else:
                parts.append(((self.compound + "s, ") if self.compound else "tyres, ") + SAY_WHEELS.get(self.wheels, "some tyres"))
        elif self.compound:
            parts.append(self.compound + "s")
        if self.box_lap is not None:
            parts.append(f"box on lap {self.box_lap}")
        if self.stops is not None:
            parts.append(f"{self.stops} {'stop' if self.stops == 1 else 'stops'} to the flag" if self.stops else "no more stops")
        return ", ".join(parts)


class MenuWriter(Protocol):
    """Sets the game's pit menu and reads it back. Only to be made once its requests are verified against the game."""
    def write(self, plan: PitPlan) -> None: ...
    def read(self) -> dict: ...         # {"fuel_l": float|None, "compound": str, "wheels": tuple|None}


LMU_MENU = "http://127.0.0.1:6397/rest/garage/PitMenu/"
PMC_DAMAGE, PMC_VE, PMC_FUEL_RATIO, PMC_TIRES = 2, 6, 7, 8
PMC_WHEEL = {"FL": 13, "FR": 14, "RL": 15, "RR": 16}


def _http_json(url: str, body=None, timeout: float = 3.0):
    import json
    import urllib.request
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"} if data else {},
                                 method="GET" if data is None else "POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else None


class LmuMenuWriter:
    """Le Mans Ultimate's pit menu, set the way the game's own UI sets it (Bin/UI.zip, app js: `getPitMenu` GETs
    PitMenu/receivePitMenu, a list of {"PMC Value", "name", "currentSetting", "default", "settings": [{"text"}]};
    `updatePitMenuEntry` POSTs PitMenu/loadPitMenu with `[entry]`, the entry as read with only currentSetting changed).
    Nothing else is ever sent: every entry posted comes from a fresh read, with an index inside its own list.

    Fuel: cars with virtual energy are refuelled by the VIRTUAL ENERGY entry (the level to fill to, 0-100 %); the FUEL
    RATIO entry is litres per percent. Litres to add become a level: the energy now plus litres / ratio."""

    def __init__(self, snap=lambda: None, http=_http_json):
        self.snap, self.http = snap, http
        self.expect: dict = {}                 # PMC value -> index written, for the read-back

    def menu(self) -> list:
        m = self.http(LMU_MENU + "receivePitMenu")
        if not isinstance(m, list):
            raise RuntimeError("the game gave no pit menu")
        return m

    @staticmethod
    def entry(menu: list, pmc: int) -> Optional[dict]:
        return next((e for e in menu if isinstance(e, dict) and e.get("PMC Value") == pmc), None)

    @staticmethod
    def texts(e: dict) -> list:
        return [str(s.get("text", "")).strip() for s in e.get("settings") or []]

    def _set(self, e: dict, idx: int) -> None:
        if not (0 <= idx < len(e.get("settings") or [])):
            raise ValueError(f"no choice {idx} for {e.get('name')}")
        self.expect[e["PMC Value"]] = idx
        if e.get("currentSetting") == idx:
            return
        self.http(LMU_MENU + "loadPitMenu", [dict(e, currentSetting=idx)])

    def _tyre_index(self, e: dict, compound: str, change: bool) -> Optional[int]:
        t = [x.lower() for x in self.texts(e)]
        if not change:
            return next((i for i, x in enumerate(t) if x.startswith("no change")), None)
        if compound:
            want = {"intermediate": "inter"}.get(compound, compound)
            return next((i for i, x in enumerate(t) if x.startswith("new") and want in x), None)
        cur = ((self.snap() or {}).get("tyre") or "").lower()      # no compound said: the one on the car
        return next((i for i, x in enumerate(t) if x.startswith("new") and cur and cur in x),
                    next((i for i, x in enumerate(t) if x.startswith("new")), None))

    def fuel_target(self, menu: list, litres: float) -> Optional[int]:
        ve, ratio = self.entry(menu, PMC_VE), self.entry(menu, PMC_FUEL_RATIO)
        car = (self.snap() or {}).get("car") or {}
        if ve is None or ratio is None or car.get("ve") is None:
            return None
        try:
            per_pct = float(self.texts(ratio)[ratio["currentSetting"]])
        except (ValueError, IndexError, KeyError, TypeError):
            return None
        if per_pct <= 0:
            return None
        now = car["ve"] * 100.0
        return int(max(0, min(len(self.texts(ve)) - 1, round(now + litres / per_pct))))

    def write(self, plan) -> None:
        menu, self.expect, missing = self.menu(), {}, []
        if plan.fuel_how:
            ve = self.entry(menu, PMC_VE)
            if plan.fuel_how == "full" and ve is not None:
                self._set(ve, len(self.texts(ve)) - 1)
            elif plan.fuel_l is not None and ve is not None:
                idx = self.fuel_target(menu, plan.fuel_l)
                if idx is None:
                    missing.append("fuel")
                else:
                    self._set(ve, idx)
            else:
                missing.append("fuel")
        if plan.wheels is not None:
            allw = self.entry(menu, PMC_TIRES)
            if len(plan.wheels) in (0, 4) and allw is not None:
                idx = self._tyre_index(allw, plan.compound, bool(plan.wheels))
                if idx is None:
                    missing.append("tyres")
                else:
                    self._set(allw, idx)
            else:
                for w, pmc in PMC_WHEEL.items():
                    e = self.entry(menu, pmc)
                    idx = None if e is None else self._tyre_index(e, plan.compound, w in plan.wheels)
                    if idx is None:
                        missing.append("tyres")
                        break
                    self._set(e, idx)
        if missing:
            raise RuntimeError("the menu has no setting for the " + " and ".join(dict.fromkeys(missing)))

    def read(self) -> dict:
        """What the game's menu now holds, as far as it matches what was written: the planned values where every entry
        reads back as written, else None for that part (confirm() then says it differs)."""
        menu = self.menu()
        ok = lambda pmc: (self.entry(menu, pmc) or {}).get("currentSetting") == self.expect.get(pmc)
        fuel_ok = PMC_VE not in self.expect or ok(PMC_VE)
        tyres_ok = all(ok(p) for p in self.expect if p in (PMC_TIRES, *PMC_WHEEL.values()))
        return {"fuel_ok": fuel_ok, "tyres_ok": tyres_ok}


def _num(word: str) -> Optional[float]:
    w = word.lower().replace(",", ".")
    try:
        return float(w)
    except ValueError:
        return NUM_WORDS.get(w)


NUM = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(NUM_WORDS, key=len, reverse=True)) + r")"


def _number_before(text: str, unit: str) -> Optional[float]:
    """"forty five litres" -> 45, "40 l" -> 40, "fuel for twelve laps" handled by the caller."""
    m = re.search(r"\b" + NUM + r"(?:[\s-]+" + NUM + r")?\s*" + unit, text, re.I)
    if not m:
        return None
    a, b = _num(m.group(1)), _num(m.group(2)) if m.group(2) else None
    if a is None:
        return None
    return a + b if b is not None and a >= 20 and a % 10 == 0 and b < 10 else a


def parse(text: str) -> Optional[PitPlan]:
    """The pit plan the driver asked for, or None when the sentence is not a pit-plan change (a question goes to Claude)."""
    t = " ".join((text or "").split())
    if not t or QUESTION.match(t) or not PIT.search(t):
        return None
    if not CHANGE.search(t) and not re.search(r"\bpit ?menu\b|^\W*(pit|box|next stop)\b", t, re.I):
        return None
    p = PitPlan()
    low = t.lower()
    if re.search(r"\bno (fuel|refuel\w*)\b|\bdon'?t (add )?(any )?fuel\b|\bwithout fuel\b", low):
        p.fuel_how, p.fuel_l = "none", 0.0
    elif re.search(r"\b(fill (it |her )?up|full tank|fill the tank|brim)\b", low):
        p.fuel_how = "full"
    elif re.search(r"\b(fuel|enough)\b.{0,20}\b(to the (end|flag|finish)|to finish)\b", low):
        p.fuel_how = "end"
    else:
        litres = _number_before(low, r"(?:litres?|liters?|l)\b")
        laps = None
        m = re.search(r"\b(?:fuel|enough)\b.{0,12}\bfor\s+" + NUM + r"(?:[\s-]+" + NUM + r")?\s+(?:more\s+)?laps?\b", low)
        if m:
            a, b = _num(m.group(1)), _num(m.group(2)) if m.group(2) else None
            laps = a + b if a is not None and b is not None and a >= 20 and b < 10 else a
        if litres is not None:
            p.fuel_how, p.fuel_l = "litres", float(litres)
        elif laps:
            p.fuel_how, p.fuel_laps = "laps", float(laps)
    for word in sorted(COMPOUNDS, key=len, reverse=True):
        if re.search(r"\b" + word + r"\b", low):
            p.compound = COMPOUNDS[word]
            break
    if re.search(r"\b(no tyres?|no tires?|keep the (tyres|tires)|no tyre change|no tire change|don'?t change (the )?(tyres|tires)"
                 r"|same (tyres|tires))\b", low):
        p.wheels = ()
    elif re.search(r"\b(all four|four tyres|four tires|all (the )?(tyres|tires)|full set|new set|fresh set)\b", low):
        p.wheels = WHEELS["all"]
    else:
        for side in ("front", "rear", "left", "right"):
            if re.search(r"\b" + side + r"s\b|\b" + side + r" (tyres|tires|pair)\b", low):
                p.wheels = WHEELS[side]
                break
    if p.compound and p.wheels is None:
        p.wheels = WHEELS["all"]          # "put mediums on" is a full set
    m = re.search(r"\b(?:box|pit|stop|come in)\w*\b.{0,12}\bon lap\s+" + NUM, low) or re.search(r"\blap\s+" + NUM + r"\b.{0,8}\b(?:box|pit|stop)", low)
    if m:
        n = _num(m.group(1))
        p.box_lap = int(n) if n else None
    m = re.search(r"\b" + NUM + r"[\s-]+stops?\b", low)
    if m and _num(m.group(1)) is not None:
        p.stops = int(_num(m.group(1)))
    elif re.search(r"\bno more stops\b|\bno (more )?pit stops?\b", low):
        p.stops = 0
    return None if p.empty() else p


def wants_read_back(text: str) -> bool:
    """"Read back the pit menu", "confirm the pit plan", "what's in the pit menu"."""
    return bool(READ_BACK.search(text or ""))


def resolve(plan: PitPlan, snap: Optional[dict], use: Optional[float], togo: Optional[float]) -> PitPlan:
    """Fuel said as laps, "to the end" or "full" turned into litres to add, from the fuel use a lap, the laps to go and
    the tank. The fuel in the tank at the stop is the fuel now, less the laps until the box lap when it is known.
    Litres are rounded up and kept within the tank. What cannot be worked out is noted and left unset."""
    p = PitPlan(plan.fuel_l, plan.fuel_laps, plan.fuel_how, plan.compound, plan.wheels, plan.box_lap, plan.stops)
    if not p.fuel_how or p.fuel_how == "none":
        return p
    fuel = snap.get("fuel") if snap else None
    cap = snap.get("fuel_cap") if snap else None
    cap = cap if cap and cap > 0 else None
    at_stop = fuel
    if fuel is not None and use and p.box_lap is not None and snap and snap.get("lap"):
        at_stop = max(0.0, fuel - use * max(0, p.box_lap - snap["lap"]))
    if p.fuel_how == "laps":
        if not use or at_stop is None:
            p.notes.append("the fuel use a lap is not measured yet, so the litres for those laps are not known")
            return p
        p.fuel_l = max(0.0, p.fuel_laps * use - at_stop)
    elif p.fuel_how == "end":
        if not use or at_stop is None or togo is None:
            p.notes.append("the laps to go or the fuel use are not known yet, so fuel to the end is not worked out")
            return p
        left = togo - (max(0, p.box_lap - snap["lap"]) if p.box_lap is not None and snap.get("lap") else 0)
        p.fuel_l = max(0.0, (max(0.0, left) + 1) * use - at_stop)   # one lap in hand, as for the start fuel
    elif p.fuel_how == "full":
        if cap is None or at_stop is None:
            p.notes.append("the tank size is not known, so a full tank is not worked out")
            return p
        p.fuel_l = cap - at_stop
    if p.fuel_l is not None:
        p.fuel_l = float(math.ceil(p.fuel_l - 1e-6))
        if cap is not None and at_stop is not None and p.fuel_l > cap - at_stop + 1e-6:
            p.fuel_l = float(max(0, math.floor(cap - at_stop)))
            p.notes.append(f"that is more than fits, so {p.fuel_l:.0f} litres fills the tank")
    return p


def read_game_menu(snap: Optional[dict]) -> Optional[dict]:
    """What the game's own pit menu shows, when the game says: RaceRoom's ticks for fuel, front and rear tyres.
    None when the game gives nothing (Le Mans Ultimate, or no snapshot)."""
    menu = (snap or {}).get("pit_menu")
    if not menu or len(menu) <= R3E_REAR:
        return None
    tick = lambda k: None if menu[k] < 0 else bool(menu[k] == 1)
    fuel, front, rear = tick(R3E_FUEL), tick(R3E_FRONT), tick(R3E_REAR)
    if fuel is None and front is None and rear is None:
        return None
    return {"fuel": fuel, "front": front, "rear": rear}


def differences(plan: PitPlan, menu: Optional[dict]) -> list:
    """What the game's menu ticks disagree with the plan on, said as short phrases ("front tyres not ticked")."""
    if not menu:
        return []
    out = []
    if plan.fuel_how and menu.get("fuel") is not None:
        want = not (plan.fuel_how == "none" or plan.fuel_l == 0)
        if want != menu["fuel"]:
            out.append("fuel is " + ("not ticked" if want else "ticked but the plan has none"))
    if plan.wheels is not None:
        for side, wheels in (("front", ("FL", "FR")), ("rear", ("RL", "RR"))):
            if menu.get(side) is None:
                continue
            want = all(w in plan.wheels for w in wheels)
            if any(w in plan.wheels for w in wheels) and not want:
                continue      # one side of an axle: RaceRoom changes a pair, nothing to compare
            if want != menu[side]:
                out.append(f"{side} tyres {'not ticked' if want else 'ticked but the plan keeps them'}")
    return out


def confirm(plan: PitPlan, snap: Optional[dict], writer: Optional[MenuWriter] = None) -> str:
    """Set the plan in the game when a verified writer is given and say what it reads back; otherwise say the plan,
    that the game's menu was not changed, and what the game's own menu still differs on (RaceRoom)."""
    said = plan.say() or "nothing changed"
    note = (" " + "; ".join(plan.notes).capitalize() + ".") if plan.notes else ""
    if writer is not None:
        try:
            writer.write(plan)
            back = writer.read()
        except Exception as e:                      # never let the menu stop the radio
            return f"Copy, pit plan {said}. I couldn't set the pit menu, {str(e)[:60]}, please set it yourself.{note}"
        wrong = []
        if "fuel_ok" in back:                       # LmuMenuWriter: each entry written reads back as written, or not
            if not back["fuel_ok"]:
                wrong.append("fuel")
            if not back["tyres_ok"]:
                wrong.append("tyres")
        else:
            if plan.fuel_l is not None and (back.get("fuel_l") is None or abs(back["fuel_l"] - plan.fuel_l) > 0.5):
                wrong.append("fuel")
            if plan.compound and back.get("compound") != plan.compound:
                wrong.append("compound")
            if plan.wheels is not None and tuple(back.get("wheels") or ()) != tuple(plan.wheels):
                wrong.append("tyres")
        if wrong:
            return f"Pit menu set, but it reads back different on {', '.join(wrong)}. Please check it.{note}"
        return f"Pit menu set and checked: {said}.{note}"
    diff = differences(plan, read_game_menu(snap))
    tail = (" The menu shows " + ", ".join(diff) + ".") if diff else (
        " The game's menu matches that." if read_game_menu(snap) else "")
    return f"Copy, pit plan {said}. I can't set the game's pit menu from here, so set it on the menu.{tail}{note}"


def read_back(plan: Optional[PitPlan], snap: Optional[dict]) -> str:
    """The plan as it stands and, in RaceRoom, how the game's own menu compares."""
    if plan is None or plan.empty():
        menu = read_game_menu(snap)
        if menu:
            ticked = [n for n, k in (("fuel", "fuel"), ("front tyres", "front"), ("rear tyres", "rear")) if menu.get(k)]
            return "No pit plan from you yet. The game's menu has " + (", ".join(ticked) if ticked else "nothing") + " ticked."
        return "No pit plan from you yet."
    diff = differences(plan, read_game_menu(snap))
    tail = (" The game's menu shows " + ", ".join(diff) + ".") if diff else (
        " The game's menu matches." if read_game_menu(snap) else "")
    return f"Pit plan: {plan.say()}.{tail}"


def fact(plan: Optional[PitPlan], can_set: bool = False) -> str:
    """The plan for the engineer's facts, and how it is changed, so a question about it is answered and a change is
    not asked to be built again."""
    head = ("PIT PLAN (set by the driver on the radio): " + plan.say() + "." if plan is not None and not plan.empty()
            else "PIT PLAN: none set by the driver yet.")
    return (head + " The driver changes it by saying it, e.g. 'set the next stop to forty litres, mediums, all four'; "
            "the program handles that and reads it back. "
            + ("It also sets the game's own pit menu (virtual energy, tyres) and checks it." if can_set else
               "The engineer cannot set the game's own pit menu (it is switched off), so the driver sets it on the menu."))
