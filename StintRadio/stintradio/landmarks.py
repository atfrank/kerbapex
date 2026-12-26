"""Where to brake, said by something the driver can see: "Turn one, brake just after the hundred board."

The distance board is worked out: the metres from the reference lap's braking point to where that lap turns in, against the
boards circuits usually have (50, 100, 150, 200, 300 m). No sim tells whether a board really stands there, so the driver can
say so ("there are no boards at turn three"), or name what they do see ("turn three, brake at the marshal post"). That is kept
per track in landmarks.json and said instead, and so is what was seen in pictures of the game (boardlook.py). A landmark is kept with the place on the lap it marks, not only the turn number:
numbers come from the reference lap and can change, and another car or a faster reference may brake somewhere else."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Optional

from driverdirector.phrasing import w as words

from .config import data_dir

BOARDS = {50: "fifty", 100: "hundred", 150: "one fifty", 200: "two hundred", 300: "three hundred"}
AT_M, NEAR_M = 5.0, 25.0          # this close to a board is "at" it; further than NEAR_M from any board, none is named
SAME_M, MOVED_M = 12.0, 40.0      # braking this close to where the landmark was named is "at" it; past MOVED_M it no longer helps
SAME_CORNER_M = 60.0              # an apex this close to the saved one is the same corner
STRAIGHT_DEG, TURNED_DEG = 4.0, 5.0
MAX_WORDS, MAX_CHARS = 5, 40


# ---- the distance board ------------------------------------------------------------------------------------------
def turn_in(lap, trace, brake: Optional[float], apex: float) -> Optional[float]:
    """Where the lap starts to turn for the corner (metres), from its positions: the first point after the braking point where
    the heading has left the approach's. None without positions, on a curved approach, or when it never clearly turns."""
    if brake is None or not trace:
        return None

    def heading(d: float) -> Optional[float]:
        a, b = lap.samples[trace.idx(d - 10)], lap.samples[trace.idx(d + 10)]
        if a[4] is None or b[4] is None or math.hypot(b[4] - a[4], b[5] - a[5]) < 5:
            return None
        return math.atan2(b[5] - a[5], b[4] - a[4])

    def off(a: float, b: float) -> float:
        return abs(math.degrees((a - b + math.pi) % (2 * math.pi) - math.pi))
    try:
        before, start = heading(brake - 45), heading(brake - 15)
        if before is None or start is None or off(before, start) > STRAIGHT_DEG:
            return None
        d = brake
        while d <= apex:
            h = heading(d)
            if h is None:
                return None
            if off(h, start) >= TURNED_DEG:
                return d
            d += 2.0
    except (TypeError, IndexError, ValueError):
        pass
    return None


def board_phrase(metres: Optional[float]) -> str:
    """"just after the hundred board" for a braking point this many metres before the corner; '' when no board is near."""
    if metres is None:
        return ""
    b = min(BOARDS, key=lambda x: abs(x - metres))
    off = b - metres                                    # + = past the board (closer to the corner)
    if abs(off) > NEAR_M:
        return ""
    return f"{'at' if abs(off) <= AT_M else 'just after' if off > 0 else 'just before'} the {BOARDS[b]} board"


# ---- what the driver named ---------------------------------------------------------------------------------------
class Landmarks:
    """Track -> [{apex, brake, rel, name}] (metres on the lap; name '' = no boards there), in landmarks.json. With "seen": true it
    comes from pictures of the game (boardlook.py), else from the driver."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or data_dir() / "landmarks.json"
        self.tracks: dict = {}
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            for t, marks in d.items():
                self.tracks[t] = [{"apex": float(m["apex"]), "brake": float(m["brake"]), "rel": str(m["rel"]), "name": str(m["name"]),
                                    **({"seen": True} if m.get("seen") else {})}
                                  for m in marks]
        except OSError:
            pass
        except (ValueError, TypeError, KeyError, AttributeError):     # not readable: kept aside, not written over
            self.tracks = {}
            try:
                self.path.replace(self.path.with_suffix(".bad.json"))
            except OSError:
                pass

    def save(self) -> bool:
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self.tracks, indent=1), encoding="utf-8")
            tmp.replace(self.path)
            return True
        except OSError:
            return False

    @staticmethod
    def _key(track: str) -> str:
        from .laps import key
        return key(track)

    def get(self, track: str, apex: float) -> Optional[dict]:
        near = [m for m in self.tracks.get(self._key(track), []) if abs(m["apex"] - apex) <= SAME_CORNER_M]
        return min(near, key=lambda m: abs(m["apex"] - apex)) if near else None

    def put(self, track: str, corner, rel: str, name: str, seen: bool = False) -> bool:
        self._drop(track, corner.apex)
        self.tracks.setdefault(self._key(track), []).append(
            {"apex": round(corner.apex, 1), "brake": round(corner.brake, 1), "rel": rel, "name": name,
             **({"seen": True} if seen else {})})
        return self.save()

    def forget(self, track: str, apex: float) -> bool:
        """True when there was one (and it is gone)."""
        return self._drop(track, apex) and self.save()

    def _drop(self, track: str, apex: float) -> bool:
        m, k = self.get(track, apex), self._key(track)
        if m is not None:
            self.tracks[k] = [x for x in self.tracks[k] if x is not m]
        return m is not None


def phrase(marks: Optional[Landmarks], track: str, corner) -> str:
    """Where to brake for this corner ("at the marshal post", "just after the hundred board"), or '' when nothing is known."""
    if corner.brake is None:
        return ""
    m = marks.get(track, corner.apex) if marks is not None else None
    if m is not None and m["name"]:
        later = corner.brake - m["brake"]               # + = this reference brakes further on than when it was named
        if abs(later) <= SAME_M:
            return f"{m['rel']} the {m['name']}"
        if abs(later) <= MOVED_M and m["rel"] == "at":
            return f"{'just after' if later > 0 else 'just before'} the {m['name']}"
    elif m is not None and (not m.get("seen") or abs(corner.brake - m["brake"]) <= SAME_M):
        return ""                                       # the driver said there are no boards here, or the pictures of this place show none
    t = getattr(corner, "turn_in", None)
    return board_phrase(t - corner.brake if t is not None else None)


# ---- naming one by voice -----------------------------------------------------------------------------------------
_NUM = {words(n): n for n in range(1, 41)}
for _k, _n in list(_NUM.items()):                    # "twenty one" and "twenty-one"
    _NUM[_k.replace("-", " ")] = _NUM[_k.replace(" ", "-")] = _n
_T = (r"(?:turn|corner)\s+(?:number\s+)?(?P<n>\d{1,2}|" + "|".join(sorted(_NUM, key=len, reverse=True))
      + r")\b(?!(?<=ty)[\s-]+(?:one|two|three|four|five|six|seven|eight|nine)\b)")      # never "turn twenty" out of "turn twenty-one"
_REL = r"(?P<rel>just before|just after|right before|right after|before|after|at|by|on)"
_X = r"(?P<x>[^,.;:!?]+)"
_MARK = r"(?:braking\s+(?:point|mark|marker|reference|landmark)|brake\s+(?:point|marker)|landmark|marker)"
_POLITE = re.compile(r"^\W*(?:(?:hey|ok|okay|so|right|please|bono|mate|can you|could you|would you|i want you to|i'd like you to)\W+)*", re.I)
_ASKS = re.compile(r"^(?:what|where|when|why|who|how|which|is|are|am|was|were|do|does|did|should|shall|can|could|would|will|have|has)\b", re.I)
_FORGET = re.compile(r"\b(?:forget|remove|delete|clear|drop)\b.*\b(?:landmarks?|markers?|boards?|" + _MARK + r")\b|^forget\s+(?:about\s+)?(?:the|my)\s+[\w ]+\s+(?:at|for|in|into)\s+" + _T, re.I)
_NOT = re.compile(r"\b(?:don't|do not|not|never|stop|can't|didn't)\b", re.I)
_NO_BOARD = re.compile(r"\b(?:no|not a|not any|isn't an?y?|aren't any|doesn't have an?y?|without)\s+(?:[\w-]+\s+){0,3}?boards?\b", re.I)
_NAMES = [re.compile(p, re.I) for p in (
    r"\bbrak(?:e|ing)\s+" + _REL + r"\s+" + _X + r"\s+(?:for|in|into|at)\s+" + _T,                # brake at the bridge for turn three
    _T + r"\W+(?:(?:i|we|you|to|should|can|is|it's)\s+){0,3}brak(?:e|ing)\s+" + _REL + r"\s+" + _X,    # turn three, brake at the bridge
    _MARK + r"\s+(?:for|at|in|into)\s+" + _T + r"\W+(?:is\s+|to\s+|as\s+)?(?:" + _REL + r"\s+)?" + _X,  # the landmark for turn three is ...
    _T + r"(?:'s)?\s+" + _MARK + r"\W+(?:is\s+)?(?:" + _REL + r"\s+)?" + _X,                       # turn three landmark is ...
    r"\buse\s+" + _X + r"\s+(?:as\s+(?:the|my|a)\s+" + _MARK + r"\s+)?(?:for|at|in|into)\s+" + _T)]  # use the bridge for turn three
_CUT = re.compile(r"\s+(?:and|but|because|so|instead|please|from now on|as (?:the|my|a)\b.*|for (?:the )?braking|there)\b.*$", re.I)
_NOT_THINGS = re.compile(r"\b(?:gears?|throttle|brakes?|pedal|bias|fuel|litres?|liters?|percent|softs?|mediums?|hards?|wets|"
                         r"metres?|meters?|seconds?|earlier|later|sooner|it|that|this|time|same|apex|limit|least|once|power|energy|abs|tc|"
                         r"engine|map|mode|drs|more|less)\b", re.I)


def _number(text: str) -> int:
    return int(text) if text.isdigit() else _NUM[text.lower()]


def parse(text: str) -> Optional[dict]:
    """{"do": "name", "n", "rel", "name"} | {"do": "no_board", "n"} | {"do": "forget", "n"}, or None for anything else (a question,
    or something that does not clearly name a thing at a corner: Claude gets those)."""
    t = _POLITE.sub("", " ".join((text or "").replace("’", "'").split()))
    turn = re.search(_T, t, re.I)
    if turn is None or _ASKS.match(t):
        return None
    n = _number(turn["n"])
    if _FORGET.search(t):
        return {"do": "forget", "n": n}
    if _NO_BOARD.search(t):
        return {"do": "no_board", "n": n}
    if _NOT.search(t):
        return None
    for pat in _NAMES:
        m = pat.search(t)
        if m is None:
            continue
        name = re.sub(r"^(?:the|a|an|that|my)\s+", "", _CUT.sub("", m["x"].strip()), flags=re.I).strip()
        board = re.fullmatch(r"(?P<b>[\w -]+?)[\s-]*(?:met(?:re|er)s?\s+)?board", name, re.I)
        name = f"{board['b']} board" if board else name
        if not name or len(name.split()) > MAX_WORDS or len(name) > MAX_CHARS or _NOT_THINGS.search(name) or not re.search(r"[a-z]", name, re.I):
            return None
        rel = (m.groupdict().get("rel") or "at").lower().replace("right ", "just ")
        return {"do": "name", "n": _number(m["n"]), "rel": "at" if rel in ("by", "on") else rel, "name": name.lower()}
    return None


def answer(svc, question: str) -> Optional[str]:
    """Carry out what the driver said about a corner's landmark and return what to say back; None when it is not about one."""
    cmd = parse(question)
    if cmd is None:
        return None
    n, marks = cmd["n"], getattr(svc, "landmarks", None)
    s, coach = getattr(svc, "sample", None), getattr(svc, "coach", None)
    if marks is None:
        return None
    if s is None or coach is None or not coach.corners:
        return "I need a reference lap here first, so I know where the turns are."
    c = next((c for c in coach.corners if c.n == n), None)
    turn = f"turn {words(n)}"
    if c is None:
        return f"I don't have a {turn} on this lap's map."
    if cmd["do"] == "forget":
        return f"Copy, landmark for {turn} forgotten." if marks.forget(s.track, c.apex) else f"I have no landmark for {turn}."
    if c.brake is None:
        return f"The reference lap doesn't brake for {turn}, so there's no braking point to mark."
    if cmd["do"] == "no_board":
        ok = marks.put(s.track, c, "at", "")
        said = f"Copy, no boards at {turn}."
    else:
        ok = marks.put(s.track, c, cmd["rel"], cmd["name"])
        said = f"Copy, {turn}, brake {cmd['rel']} the {cmd['name']}."
    return said if ok else said + " I couldn't save it, so it's for this session only."


def facts(svc) -> str:
    """The braking marks as one line for the engineer's facts, '' when there are none."""
    s, coach = getattr(svc, "sample", None), getattr(svc, "coach", None)
    if s is None or coach is None:
        return ""
    marks, out = getattr(svc, "landmarks", None), []
    for c in coach.corners:
        p = phrase(marks, s.track, c)
        if p:
            m = marks.get(s.track, c.apex) if marks is not None else None
            how = "estimated" if not (m and m["name"] and m["name"] in p) else "seen in pictures of the game" if m.get("seen") else "named by the driver"
            out.append(f"turn {c.n} {p} ({how})")
    return ("BRAKING MARKS (the reference lap's braking points; an estimated board is worked out from the metres to the turn-in, whether "
            "it stands there is not known): " + "; ".join(out) + ".") if out else ""
