"""The braking guide on the overlay: the turn number, the metres to the reference lap's braking point, and BRAKE NOW there.

Two halves that only share the small dict of `view`: StintRadio says which braking point is next (/api/brake, asked about ten
times a second), and the overlay window counts the metres down at the car's speed between two answers (`Countdown`). The
drawing is overlay_scene.guide_items. It is apart from the spoken calls: switching one never switches the other."""
from __future__ import annotations

import re
import time
from typing import Optional

LIT_M = 300.0          # the guide is up over the last this many metres
HOLD_M = 60.0          # how far past the braking point BRAKE NOW stays up (never past the apex)
OLD_S = 0.6            # a reading older than this is not counted down any further: nothing is shown
RELATCH_M = 15.0       # once a turn's cue is up, a reading that steps back less than this does not take it away
SEEN_S = 5.0           # no overlay window has asked for this long: none is up that can show the guide
POLL_S, IDLE_S, LOOK_AHEAD_S = 0.1, 0.5, 2.0      # how often the overlay asks: near a braking point, and further off


# ---- in StintRadio --------------------------------------------------------------------------------------------------
def next_brake(corners: list, dist: float, track_len: float = 0.0) -> Optional[tuple]:
    """(corner, metres to its braking point): the corner whose braking point was passed less than HOLD_M ago (the metres are
    then zero or negative), else the next one ahead. Corners the reference takes without braking are left out."""
    wrap = lambda d: d % track_len if track_len > 0 else d
    best, passed = None, None
    for c in corners:
        if c.brake is None:
            continue
        past = wrap(dist - c.brake)
        if 0 <= past < min(HOLD_M, wrap(c.apex - c.brake)) and (passed is None or past < -passed[1]):
            passed = (c, -past)
        ahead = wrap(c.brake - dist)
        if ahead > 0 and (best is None or ahead < best[1]):
            best = (c, ahead)
    return passed or best


def is_on(svc) -> bool:
    said = getattr(svc, "brake_guide_on", None)       # by radio, until restart
    return said if said is not None else bool(getattr(getattr(svc, "cfg", None), "brake_guide", True))


def shown(svc) -> bool:
    """An overlay window that knows the guide is up. One started before StintRadio was updated keeps its old code, and the
    Edge window has no guide."""
    asked = getattr(svc, "brake_guide_asked", None)
    return asked is not None and time.monotonic() - asked < SEEN_S


def view(svc) -> dict:
    """The next braking point for the overlay: {"on", "n", "ahead" (metres; zero or less: brake now), "v" (m/s), "look", "gear",
    "mark"}. Only {"on"} when there is nothing to count down to: switched off, not driving, slow, in the pit lane, no
    reference lap. Takes no lock, since it is asked so often."""
    out = {"on": is_on(svc)}
    s, coach = svc.sample, svc.coach
    if (not out["on"] or s is None or coach is None or svc.status != "driving" or s.speed <= 60
            or (svc.sessions.in_pits and svc._info is not None)):
        return out
    got = next_brake(coach.corners, s.dist, s.track_len)
    if got is not None:
        c, ahead = got
        out.update({"n": c.n, "ahead": round(ahead, 1), "v": round(s.speed / 3.6, 1), "look": c.look or "", "gear": c.gear,
                    "mark": _mark(svc, s, c)})
    return out


def _mark(svc, s, c) -> str:
    """The trackside cue the engineer calls for this corner ("just after the hundred board"), so that the overlay and the radio
    say the same; '' in a StintRadio without those calls, or when they are off or know none."""
    if getattr(getattr(svc, "board_look", None), "active", False):
        return ""                                     # it could be in the pictures, and be read back as a board that stands there
    try:
        said = svc._brake_mark(s, c)
        return said if isinstance(said, str) else ""
    except Exception:                                 # the guide does not need it
        return ""


# ---- on the radio ---------------------------------------------------------------------------------------------------
# "Braking points" alone is about the spoken calls ("stop calling the braking points"); the guide needs its name, or show / hide.
_GUIDE = r"(?:visual\s+)?brak(?:e|ing)\s+(?:points?\s+)?guides?\b"
_POINTS = r"brak(?:e|ing)\s+(?:points?|markers?)(?:\s+(?:on|from)\s+(?:the|my)\s+(?:overlay|screen))?(?:\W+(?:please|again|now|mate))*\W*$"
_NOT = r"(?:don'?t|do not|stop|no longer|quit)"
_OFF = re.compile(rf"\b(?:(?<!n't )(?<!not )hide|remove|stop|no more|turn off|switch off|disable|cancel|{_NOT}\s+(?:show|display|turn on|put)\w*)\b.{{0,25}}?{_GUIDE}"
                  rf"|\b(?:turn|switch|take)\s+(?:the\s+|that\s+|my\s+)?{_GUIDE}\s+(?:off|away)\b"
                  rf"|\b(?:(?<!n't )(?<!not )hide|remove|{_NOT}\s+(?:show|display)(?:ing)?)\b.{{0,15}}?{_POINTS}", re.I)
_ON = re.compile(rf"\b(?:show|display|turn on|switch on|enable|bring back|put|put up)\b.{{0,25}}?{_GUIDE}"
                 rf"|\b(?:turn|switch)\s+(?:the\s+|that\s+|my\s+)?{_GUIDE}\s+(?:back\s+)?on\b"
                 rf"|\b(?:show|display|put up|bring back)\b.{{0,15}}?{_POINTS}", re.I)


def parse(text: str) -> Optional[bool]:
    """True: show the guide, False: hide it, None: about something else."""
    text = (text or "").replace("’", "'")
    return False if _OFF.search(text) else True if _ON.search(text) else None


def answer(svc, question: str) -> Optional[str]:
    """Switch the guide if that was asked, and what to say back; None when the question is about something else."""
    want = parse(question)
    if want is None:
        return None
    svc.brake_guide_on = want
    if not want:
        return "Copy, braking guide off."
    if not shown(svc):
        return "Copy, braking guide on. Your overlay isn't showing it yet, restart the overlay window when you can."
    return "Copy, braking guide on." + ("" if getattr(svc, "coach", None) is not None else " It starts once we have a reference lap.")


def facts(svc) -> str:
    """One line for the engineer's facts, '' when not driving."""
    if getattr(svc, "sample", None) is None:
        return ""
    return ("BRAKING GUIDE on the overlay window (turn number, metres to the reference lap's braking point, then BRAKE NOW): "
            + ("on; 'hide the braking guide' turns it off." if is_on(svc) else "off; 'show the braking guide' turns it on.")
            + ("" if shown(svc) else " No overlay window that can show it is up: the see-through overlay has to be started, or restarted."))


# ---- in the overlay window ------------------------------------------------------------------------------------------
class Countdown:
    """The last answer of `view`, counted down at the car's speed until the next one."""

    def __init__(self) -> None:
        self.last, self.at, self.v = None, 0.0, 0.0
        self.cued = None                              # the turn whose BRAKE NOW is up

    def reading(self, b: Optional[dict], now: float) -> None:
        """One answer (None when it could not be read: the last one counts on until it is too old)."""
        if b is None:
            return
        if b.get("n") is None:
            self.last = None
            return
        same = self.last is not None and (self.last["n"], self.last["ahead"]) == (b["n"], b["ahead"])
        self.last, self.at = b, now
        self.v = 0.0 if same else b["v"]              # not moving although it has a speed: the game is paused

    def now(self, now: float) -> Optional[dict]:
        """{"n", "ahead" (metres, never below 0), "now" (brake!), "look", "gear", "mark"} for this frame; None when nothing is near."""
        if self.last is None or now - self.at > OLD_S:
            self.cued = None
            return None
        b = self.last
        ahead = b["ahead"] - self.v * max(0.0, now - self.at)
        cue = ahead <= 0 or (self.cued == b["n"] and ahead < RELATCH_M)
        self.cued = b["n"] if cue else None
        if ahead > LIT_M:
            return None
        return {"n": b["n"], "ahead": max(0.0, ahead), "now": cue, "look": b.get("look"), "gear": b.get("gear"), "mark": b.get("mark")}

    def wait(self) -> float:
        """Seconds until the next question is worth asking."""
        b = self.last
        return POLL_S if b is not None and b["ahead"] < LIT_M + LOOK_AHEAD_S * b["v"] else IDLE_S
