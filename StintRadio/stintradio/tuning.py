"""The few things self-improvement mode may change by itself, each within fixed limits. Kept in improve/tuning.json in the data folder,
apart from the settings, so taking a change back is putting the old value back. Whatever is in the file, only values within the limits
are used, and only for the kinds of call listed here: flags, penalties, fuel, traffic, pit calls and answers can never be made quieter."""
from __future__ import annotations

import copy
import json
import threading
import time
from pathlib import Path
from typing import Optional

from .diary import fact

KINDS = ("gap", "place", "progress", "praise", "lap", "race", "tyres", "habit", "experiment", "turn", "debrief", "line", "shift", "plan",
         "focus", "ffb")
# knob -> (per kind of call, lowest, highest, what it does)
KNOBS = {
    "gap_s": (True, 0, 180, "at least this many seconds between two calls of this kind"),
    "same_s": (True, 0, 600, "the same thing (numbers aside) is not said again within this many seconds"),
    "shelf_s": (True, 4, 60, "a call of this kind that could not be said within this many seconds is dropped"),
    "turn_laps": (False, 1, 10, "a corner's turn number is said again at the earliest this many laps later (normally 3)"),
    "turn_lead_s": (False, 0, 3, "turn numbers and the focus call begin up to this many seconds earlier"),
    "listen_confidence": (False, 0.4, 0.8, "how sure it must be that it heard its name in hands-free mode: lower = missed less often, more false alarms"),
}
NOTE_LEN, NOTES = 160, 3


LABELS = {"gap_s": "{k} calls at least {v:g} seconds apart", "same_s": "the same {k} call not again within {v:g} seconds",
          "shelf_s": "{k} calls dropped when they are more than {v:g} seconds late", "turn_laps": "each turn number again after {v:g} laps",
          "turn_lead_s": "turn calls {v:g} seconds earlier", "listen_confidence": "listening for the name at {v:g}"}


def label(knob: str, kind: Optional[str], value: float) -> str:
    """The change in plain words, to say and to show."""
    return LABELS[knob].format(k={"ffb": "force feedback", "progress": "lap-time progress"}.get(kind, kind), v=value)


def valid(knob: str, kind: Optional[str], value) -> bool:
    k = KNOBS.get(knob)
    if k is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return k[1] <= value <= k[2] and ((kind in KINDS) if k[0] else not kind)


class Tuning:
    def __init__(self, path: Optional[Path] = None, now=time.monotonic):
        self.path, self.now = path, now
        self.lock = threading.Lock()
        self.last: dict = {}                    # kind, or (kind, fact) -> when it was last heard
        self.values: dict = {"notes": []}
        try:
            d = json.loads(path.read_text(encoding="utf-8")) if path else {}
        except (OSError, ValueError):
            d = {}
        self.put(d if isinstance(d, dict) else {}, save=False)

    def put(self, d: dict, save: bool = True) -> None:
        """Take these values, as far as they are within the limits."""
        new: dict = {"notes": []}
        for k, (per_kind, *_rest) in KNOBS.items():
            v = d.get(k)
            if per_kind:
                new[k] = {kind: x for kind, x in v.items() if valid(k, kind, x)} if isinstance(v, dict) else {}
            elif valid(k, None, v):
                new[k] = v
        notes = d.get("notes")
        if isinstance(notes, list):
            new["notes"] = [" ".join(n.split())[:NOTE_LEN] for n in notes if isinstance(n, str) and n.strip()][-NOTES:]
        self.values = new
        if save and self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(new, indent=1), encoding="utf-8")
            tmp.replace(self.path)

    def copy(self) -> dict:
        return copy.deepcopy(self.values)

    def with_change(self, knob: str, kind: Optional[str], value) -> dict:
        d = self.copy()
        if knob == "answer_note":
            d["notes"] = [*d["notes"], value][-NOTES:]
        elif KNOBS[knob][0]:
            d[knob][kind] = value
        else:
            d[knob] = value
        return d

    # ---- used by the engineer --------------------------------------------------------------------------------------
    def get(self, knob: str, default):
        return self.values.get(knob, default)

    def stops(self, kind: str, text: str) -> str:
        """Why this call is not made now, or ''."""
        if kind not in KINDS:
            return ""
        now = self.now()
        for knob, key in (("gap_s", kind), ("same_s", (kind, fact(text)))):
            wait, was = self.values[knob].get(kind, 0), self.last.get(key)
            if wait and was is not None and now - was < wait:
                return knob
        return ""

    def heard(self, kind: str, text: str) -> None:
        if kind in KINDS:
            if len(self.last) > 2000:
                self.last.clear()
            self.last[kind] = self.last[(kind, fact(text))] = self.now()

    def expires(self, kind: str, secs: float) -> float:
        return min(secs, self.values["shelf_s"].get(kind, secs))

    def notes(self) -> str:
        """For the prompt that answers questions."""
        n = self.values["notes"]
        return "HOW THIS DRIVER LIKES THE ANSWERS (style only, the rules above come first): " + " ".join(n) if n else ""
