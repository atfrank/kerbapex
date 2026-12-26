"""Different ways to say the calls that come back all race long. The race watch and the engineer decide what is said and when;
this only changes the words, never what they mean or claim more than is known: a line that is not known here is said as it is. Each way is used
once before any comes back, so the same sentence is not heard twice in a row."""
from __future__ import annotations

import random
import re
from typing import Optional

# (the call as it is made, the other ways to say it); {0}, {1} are what the brackets matched
LINES = [
    (r"Local yellow ahead, careful\.", ["Yellow ahead, eyes up.", "Careful, yellows ahead of you.", "Yellows out in front of you, watch it.",
                                         "Trouble ahead, yellow flag. Stay sharp.", "Yellow flag. No passing, pick your way through."]),
    (r"Blue flag, faster car behind\. Let them by\.", ["Blue flag. Let this one go, it isn't your fight.", "Blues for you. Give them room.",
                                                          "Faster car behind, blue flag. Let them through cleanly."]),
    (r"Green flag, we're racing again\.", ["Green, green, green! Go!", "And we're green! Get after them.", "Green flag! Back to work."]),
    (r"Safety car\. Full course yellow, keep to the delta\.", ["Full course yellow, safety car's out. Mind the delta.",
                                                               "Safety car! Slow it down and stay on the delta."]),
    (r"You have a penalty\. Check the screen\.", ["They've given us a penalty. It's on your screen.", "Bad news, that's a penalty. Check the screen."]),
    (r"Penalty cleared\.", ["That's the penalty done. Head down now.", "Penalty's gone, we're clean again."]),
    (r"It's started to rain\.", ["Rain! First drops are down.", "Here comes the rain. Careful on the way in."]),
    (r"Rain has stopped, the track will start to dry\.", ["That's the rain done. It'll dry from here."]),
    (r"Track's getting properly wet\. Think about wets\.", ["It's soaking out there. Have a think about wets."]),
    (r"Track is drying out, slicks soon\.", ["It's coming to us, nearly slick weather."]),
    (r"(\w+) laps to go\.", ["{0} laps left. Make them count.", "{0} to go. Keep it tidy.", "Just {0} laps now."]),
    (r"Last lap\. Bring it home\.", ["This is it, last lap! Everything you've got.", "Final lap! Clean and quick, bring it home."]),
    (r"(\w+) minutes to go\.", ["{0} minutes left on the clock.", "{0} minutes. Plenty can still happen.", "We're into the last {0} minutes."]),
    (r"That's the chequered flag\. P(\d+)\. Well done\.", ["Chequered flag! P{0}. Great job today.", "And that's the flag! P{0}, really well driven."]),
    (r"Fuel's good to the flag, about (.+) in hand\.", ["Forget about fuel, there's {0} to spare.", "Fuel's no problem, {0} in hand. Push.",
                                                         "You're fine on fuel, {0} extra."]),
    (r"Fuel is tight to the flag\. Lift and coast a little, about (.+) a lap\.",
     ["We're marginal on fuel. Save me {0} a lap, lift a touch early.", "Fuel's going to be close. I need {0} a lap from you."]),
    (r"Tyres are about half gone\. The (.+) is working hardest\.", ["Halfway through the tyres. Look after the {0}."]),
    (r"Lap time (.+)\.", ["{0} that time.", "{0} on that one.", "That was a {0}."]),
    (r"Turn ([\w -]+), brake ((?:just|at|before|after) .+)\.", ["Turn {0} next, brake {1}.", "Into turn {0}, brakes {1}.",
                                                                "Here's turn {0}. Brake {1}."]),
    (r"Turn ([\w -]+)\.", ["Turn {0} next.", "Here's turn {0}.", "Into turn {0}."]),
    (r"P(\d+), (.+ ahead.*), (.+ behind)\.", ["You're P{0}. {1}, and {2}.", "{1}. {2}. That's P{0}.", "Still P{0}. {1}, {2}."]),
    (r"Up to P(\d+)\.", ["Yes! That's P{0}!", "P{0} now, nice!", "Moving up, that's P{0}!", "P{0}! Keep it coming."]),
    (r"Down to P(\d+)\.", ["We're back to P{0}. Shake it off.", "That's P{0} now. We'll get it back.", "P{0}. Regroup, plenty to fight for."]),
    (r"I'm with you, (\w+)\.", ["Right, {0}, I'm on the radio. Let's have some fun.", "Radio's good, {0}. Show me something.",
                                "{0}, I've got you on screen. Let's go."]),
    (r"Go ahead, (\w+)\.", ["Yes, {0}?", "I'm listening, {0}.", "Talk to me, {0}."]),
]
LINES = [(re.compile(p), more) for p, more in LINES]

EXCITED = {"flag", "gap", "traffic", "finish", "praise", "progress", "penalty", "place"}


def mood(kind: str, text: str) -> str:
    """"up" for what happens now or is worth being pleased about, "" for information."""
    return "up" if kind in EXCITED or "!" in text else ""


class Wording:
    def __init__(self, seed: Optional[int] = None):
        self.rng = random.Random(seed)
        self.bags: dict = {}                       # call -> the ways not used yet this round
        self.last: dict = {}

    def vary(self, text: str) -> str:
        for i, (pat, more) in enumerate(LINES):
            m = pat.fullmatch(text)
            if m is None:
                continue
            bag = self.bags.get(i)
            if not bag:
                bag = [None, *more]                # None: as it was
                self.rng.shuffle(bag)
                if bag[-1] == self.last.get(i, ""):
                    bag.insert(0, bag.pop())
                self.bags[i] = bag
            way = self.last[i] = bag.pop()
            if way is None:
                return text
            # a number word is only capital where the sentence starts with it
            groups = [g if re.match(r"P?\d|[A-Z]\w* ", g) or pat.pattern.startswith(("I'm", "Go")) else g[:1].lower() + g[1:]
                      for g in m.groups()]
            out = way.format(*groups)
            return re.sub(r"(^|[.!?] )([a-z])", lambda x: x[1] + x[2].upper(), out)
        return text
