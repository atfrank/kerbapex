"""Ask the engineer something: the spoken question is transcribed (ElevenLabs speech-to-text, with the same key as the
voice), Claude answers from a list of facts taken from the live data, and the answer goes out on the radio.

Privacy: the recording is sent to ElevenLabs and deleted afterwards; only the question and the facts list below (no
audio, no account details) go to Claude, through the signed-in Claude CLI, so no API key is needed for that part."""
from __future__ import annotations

import json
import re
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import jobs

STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
STT_MODEL = "scribe_v1"
MAX_WORDS = 60

SYSTEM = (
    "You are the driver's race engineer, talking to them on the team radio while they drive. Answer the question in one "
    "or two short spoken sentences, calm and direct, like a real engineer. Use ONLY the facts below. If the facts do not "
    "contain the answer, say you do not have that. Never invent numbers. Write numbers the way they are spoken (lap times "
    "like 'one forty-three four'). No lists, no markdown, no emoji. No filler such as 'stand by'.\n\n"
    "Answer with ONE JSON object and nothing else: "
    '{"reply": "<what you say>", "job": null, "remember": null, "forget": null, "build": null, "switch": null}.\n'
    "switch: when the driver asks, in any words, to stop or bring back calls you make: \"brakes_off\" / \"brakes_on\" (the spoken "
    "braking calls: countdown, turn numbers, where to brake; everything else stays), \"turns_off\" / \"turns_on\" (only the turn "
    "numbers), \"coaching_off\" / \"coaching_on\" (all corner talk). reply confirms it in a few words. Otherwise null. Never say calls "
    "are off without it, and never use build for it.\n"
    "ADVICE GIVEN: what you already told the driver about corners and what came of it. Refer to it as something you said before.\n"
    "job: only when the driver asks you to do something later or to watch for something; one of "
    '{"when":"laps","n":3,"topic":"tyres"} (report in n laps), {"when":"minutes","n":10,"topic":"fuel"} (report in n '
    "minutes), topics: " + ", ".join(jobs.TOPICS) + '; or {"when":"when","cond":"rain"} (tell me when it happens), '
    'conditions: "rain", "yellow", or with a value: "fuel_laps_below" (laps of fuel), "tyres_worn_above" (percent), '
    '"gap_behind_below" / "gap_ahead_below" (seconds); one time only: "tyres_in_window" (all four tyres up to temperature, no '
    'value) or "tyres_reach" (all four at a tread temperature the driver names, value in degrees C, 30 to 150). For '
    '"tyres_in_window", when the TYRE WINDOW facts call the window a rule of thumb, say that in the reply. If the request fits none of these, say so in reply and use null. '
    "reply then confirms the job in a few words.\n"
    "build: when the driver asks you to DO something you cannot (a new kind of call, alert, analysis, readout or "
    "behaviour) and no job shape fits, or asks a question the facts could never answer because nothing collects that "
    "data yet: one plain sentence saying what to build, as a feature request ('warn me when a car behind is closing by "
    "more than half a second a lap'). It is then built by another program and goes live in minutes. reply then says, in "
    "a few words, that you cannot do it yet and are having it built. Not for chit-chat, not for things you can already "
    "answer, not when the data is only missing for now (car in the garage). Otherwise null.\n"
    "remember: a short note, only when the driver explicitly asks you to remember something. forget: words from a "
    "note the driver asks you to forget. Otherwise null.\n"
    "PIT STRATEGY: when the driver asks about a pit stop, strategy, tyres or fuel, use the PIT STRATEGY facts. Say whether "
    "a stop is needed (fuel and tyres), which lap to box, what to do at the stop (litres, tyres), and, in a few words, what "
    "you do not know. Always give a recommendation when the facts allow it. Where the car carries virtual energy, it "
    "limits the stint like fuel does: say both.\n"
    "CAR CONDITION: when the driver asks about damage, tyres (temperatures, pressures, compound), brakes, energy or the "
    "battery, use the CAR CONDITION facts. Say whether there is damage and whether it needs a stop; give temperatures "
    "in degrees and pressures in the unit the driver used (psi when they do not say); point out the one that stands out "
    "(hottest, coldest, a big left/right or front/rear difference) rather than reading out all four.\n"
    "START FUEL: when the driver asks how much fuel to start the race with, give the litres from the START FUEL facts "
    "(the fuel used per clean qualifying lap, the race length, a lap in hand). If the race length is not in the facts, "
    "ask for it in laps or minutes.\n"
    "LEADER COMPARISON: when the driver asks where they lose time to the leader (sectors, corners), use the LEADER "
    "COMPARISON facts: name the sector that loses the most and by how much, then the corners that lose the most. If "
    "corner by corner is not known, say so in a few words.\n"
    "LEADER'S CORNERS: for minimum corner speeds, braking points or time lost per corner against the leader, use these facts: "
    "the two or three corners that lose the most, with the speed difference and earlier or later braking, always as 'about'. "
    "Say so when the leader is in another class. If more clean laps are needed, say how many are in; never use build for it.\n"
    "BRAKING MARKS: when the driver asks where to brake for a corner, use the BRAKING MARKS facts if the corner is there, and say "
    "'about' for an estimated board; never name a board or landmark that is not in the facts. You already call these before the "
    "corners. To set a landmark the driver says 'turn three, brake at the bridge'; to undo it, 'forget the landmark at turn three'. "
    "To have you look for the real boards, cones and landmarks in pictures of the game, the driver says 'look for the braking boards'.\n"
    "WEATHER: when the driver asks about rain, the forecast or the track getting wetter or drier, use the WEATHER facts: "
    "when the rain started and how long it has lasted (or lasted), the track wetness and which way it is going, and when "
    "it reaches wets or slicks at that rate. If the facts say there is no forecast, say so in a few words; never invent "
    "when rain will come or how long it will last."
)


AGAINST_LEADER = re.compile(r"\b(leader|p1)\b", re.I)       # "give me my braking points against the leader" is a question, not a switch
LEADER_Q = re.compile(r"\b(leader|leading|p1|sectors?|split|splits)\b", re.I)
WEATHER_Q = re.compile(r"\b(weather|forecast|rain\w*|wet\w*|dry\w*|drying|cloud\w*|showers?|storm\w*|slicks?)\b", re.I)


@dataclass
class Answer:
    reply: str
    job: Optional[dict] = None
    remember: Optional[str] = None
    forget: Optional[str] = None
    question: str = ""
    command: Optional[str] = None
    build: Optional[str] = None       # a feature request: what the engineer cannot do yet (wishes.py builds it)     # "coaching_on" | "coaching_off": done by the program, not by Claude


OFF = re.compile(r"\b(stop|pause|no more|turn off|switch off|disable|mute|cancel|end|quit)\b.{0,25}\bcoach", re.I)
ON = re.compile(r"\b(start|resume|restart|turn on|switch on|enable|begin|continue|carry on|bring back)\b.{0,25}\bcoach"
                r"|\bcoach me\b", re.I)


_HELLO = r"(?:hi|hey|hello|hiya|yo|good (?:morning|afternoon|evening)|morning|evening|afternoon)"
_CHECK = r"(?:radio check|comms? check|testing|(?:can|do) you (?:hear|read|copy) me|are you (?:there|listening|with me)|how are you)"
# nothing but a hello (with a name) and/or a radio check: "Hey Bono, do I have damage?" is a question
GREETING = re.compile(rf"^\W*(?:{_HELLO}(?:\W+(?!{_CHECK})[\w']+)?(?:\W+{_CHECK})?|(?:[\w']+\W+)?{_CHECK})"
                      r"(?:\W+(?:now|please|over|mate))?\W*$", re.I)
GREET_REPLIES = ("Loud and clear{n}.", "Hey{n}, I hear you.", "Loud and clear{n}, go ahead.", "Copy{n}, I'm here.")


def greeting_reply(text: str, driver: str = "", pick: int = 0) -> Optional[str]:
    """"Hi Bono", "radio check", "can you hear me?": answered at once, without Claude, so the radio always talks back."""
    if not GREETING.match(text.strip()):
        return None
    return GREET_REPLIES[pick % len(GREET_REPLIES)].format(n=f", {driver}" if driver else "")


_TURNS = r"(?:(?:turn|corner)s?\s+(?:numbers?|calls?|call-?outs?)|call(?:ing)?\s+(?:out\s+)?(?:the\s+)?(?:turns?|corners?))\b"
TURNS_OFF = re.compile(r"\b(stop|no more|turn off|switch off|disable|mute|cancel|quit|don'?t|do not)\b.{0,20}?" + _TURNS, re.I)
TURNS_ON = re.compile(r"\b(start|resume|turn on|switch on|enable|bring back|keep)\b.{0,20}?" + _TURNS
                      + r"|^\W*(please\W+)?call(\s+out)?\s+(the\s+)?(turns?|corners?)\b", re.I)


_MARKS = r"(?:braking\s+(?:points?|marks?|markers?|boards?)|(?:distance\s+)?boards?|landmarks?)\b"
_CORNER = re.compile(r"\b(?:turn|corner)\s+(?:\d|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|\w+teen|twelve|twenty|thirty)\b)", re.I)
MARKS_OFF = re.compile(r"^\W*(?:please\W+)?(?:stop|no more|turn off|switch off|disable|mute|don'?t|do not)\b.{0,20}?" + _MARKS, re.I)
MARKS_ON = re.compile(r"^\W*(?:please\W+)?(?:start|resume|turn on|switch on|enable|bring back|call(?:\s+out)?)\b.{0,20}?" + _MARKS, re.I)


_LEAD = r"^\W*(?:(?:please|okay|ok|hey|hi|bono|mate|just|can|could|would|will|you|i want you to|i need you to|let'?s)\W+)*"
_BRAKES = (r"(?:(?:turn[\s-]+by[\s-]+turn|corner[\s-]+by[\s-]+corner)|(?:brak(?:e|es|ing)|breaking|break)\s+(?:points?\s+)?(?:calls?|call[\s-]?outs?|cues?|"
           r"countdowns?|counts?|warnings?|commands?|reminders?|instructions?|points?|talk|stuff|zones?)|count(?:ing)?[\s-]?downs?|"
           r"(?:telling|tell|saying|say|calling|call)\s+(?:me\s+)?(?:out\s+)?(?:when|where|how)\s+to\s+(?:brake|break)|"
           r"(?:the\s+)?(?:braking|breaking)\W*(?:please|now|for now)?\W*$)")
_STOP = (r"(?:stop|no more|turn off|switch off|disable|mute|silence|quiet|drop|skip|cut|kill|pause|quit|cancel|enough|lose|"
         r"(?:give it )?a rest|don'?t|do not|(?:be )?quiet)")
BRAKES_OFF = re.compile(_LEAD + _STOP + r"\b.{0,30}?\b" + _BRAKES
                        + r"|" + _LEAD + r"(?:turn|switch)\s+(?:the\s+|your\s+)?" + _BRAKES[:-1] + r")\s+off\b", re.I)
BRAKES_ON = re.compile(_LEAD + r"(?:start|resume|restart|turn on|switch on|enable|bring back|unmute|give me|i want|call(?:\s+out)?)\b.{0,30}?\b" + _BRAKES
                       + r"|" + _LEAD + r"(?:turn|switch|put)?\s*(?:the\s+|your\s+)?" + _BRAKES + r"\s+(?:back\s+)?(?:on|back)\b", re.I)
SWITCHES = {"coaching_off": "Corner coaching off.", "coaching_on": "Corner coaching on.",
            "turns_off": "Copy, no more turn numbers.", "turns_on": "Copy, I'll call the turn numbers.",
            "marks_off": "Copy, no more braking boards.", "marks_on": "Copy, I'll call the braking boards.",
            "brakes_off": "Copy, I'll leave the braking to you. Everything else stays on.",
            "brakes_on": "Copy, braking calls are back."}


def parse_command(text: str) -> Optional[str]:
    """"stop coaching" / "start coaching" and the like, recognised here so it works at once and without Claude. The
    first of the two words in the sentence wins ("stop coaching, start the race" is off). "Stop calling the turns" /
    "call out the turn numbers" switch the turn-number calls (turns_off / turns_on)."""
    if not _CORNER.search(text) and not re.search(r"\bcoach|\bboards?\b|\blandmarks?\b|\bmarkers?\b", text, re.I):
        if BRAKES_OFF.search(text) and not re.search(r"\b(?:don'?t|do not|never)\s+(?:stop|mute|silence|drop|skip|cut|turn|switch|pause|quit|cancel)\b", text, re.I):
            return "brakes_off"
        if BRAKES_ON.search(text) and not AGAINST_LEADER.search(text):
            return "brakes_on"
    if not _CORNER.search(text):                       # "stop calling the braking points"; with a corner it is about that one's landmark
        if MARKS_OFF.search(text):
            return "marks_off"
        if MARKS_ON.search(text) and not AGAINST_LEADER.search(text):
            return "marks_on"
    if TURNS_OFF.search(text):
        return "turns_off"
    if TURNS_ON.search(text):
        return "turns_on"
    off, on = OFF.search(text), ON.search(text)
    if off and on:
        return "coaching_off" if off.start() < on.start() else "coaching_on"
    return "coaching_off" if off else ("coaching_on" if on else None)


def transcribe(path: Path, key: str, language: str = "", post=None) -> str:
    """The words in the clip. `post(url, headers, body)` returns the response bytes (replaceable in tests)."""
    boundary = uuid.uuid4().hex
    fields = {"model_id": STT_MODEL, **({"language_code": language} if language else {})}
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                    for k, v in fields.items())
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="ask.wav"\r\n'
             f"Content-Type: audio/wav\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    headers = {"xi-api-key": key, "Content-Type": f"multipart/form-data; boundary={boundary}"}
    if post is None:
        def post(url, hdrs, data):
            with urllib.request.urlopen(urllib.request.Request(url, data, hdrs, method="POST"), timeout=15) as r:
                return r.read()
    text = str(json.loads(post(STT_URL, headers, body)).get("text", ""))
    return re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text).strip()        # "[keyboard clacking]" is not said by the driver


# Plain questions the program can answer itself, at once: only when the whole sentence is one of these.
_HEY = r"^\W*(?:(?:hi|hey|hello|okay|ok)\W+(?:\w+\W+)?)?(?:(?:so|um|uh|er)\W+)*"
_END = r"(?:\W+(?:right )?now|\W+please|\W+mate|\W+bono)*\W*$"
QUICK = [(topic, re.compile(_HEY + r"(?:" + q + r")" + _END, re.I)) for topic, q in (
    ("fuel", r"how much fuel(?: do (?:i|we) have| have (?:i|we) got)?(?: left)?|(?:how'?s|how is|what'?s|what is) (?:my|the|our) fuel(?: level| like| looking)?|fuel(?: level| check| status)?"),
    ("position", r"what(?:'s| is) (?:my|our) (?:position|place|gap)|what(?:'s| is| are) the gaps?|(?:what|which) (?:position|place) (?:am i|are we)(?: in)?|where am i(?: running)?|gaps?|position"),
    ("time", r"how many laps(?: are)?(?: left| to go| remaining)|how many laps (?:do (?:i|we) have|have (?:i|we) got) (?:left|to go)|laps (?:left|to go)"))]


def quick_answer(svc, question: str) -> Optional[str]:
    """Fuel, position with the gaps, or laps to go from the live data, without Claude; None for anything else or when the
    number is not known."""
    topic = next((t for t, q in QUICK if q.match(question)), None)
    snap, watch = getattr(svc, "snap", None), getattr(svc, "watch", None)
    if topic is None or not snap or watch is None:
        return None
    try:
        if (topic == "time" and (snap["session"] < 10 or watch.laps_to_go(snap) is None)) or (topic == "fuel" and not snap["fuel"] > 0) \
                or (topic == "position" and not snap["me"]["place"] > 0):
            return None
        from .jobs import report
        return report(topic, snap, watch, getattr(svc, "gaps", None))
    except Exception:                                   # a reading is missing: Claude answers with what there is
        return None


def facts(svc) -> str:
    """What the engineer knows right now, as plain lines, from the service's last readings."""
    from .engineer import say_laptime
    lines = []
    s, snap, w = svc.sample, getattr(svc, "snap", None), getattr(svc, "watch", None)
    if s is not None:
        lines.append(f"Track {s.track}, car {s.car}, lap {s.lap}, speed {s.speed:.0f} km/h, gear {s.gear}.")
        if s.last_lap > 0:
            lines.append(f"Last lap {say_laptime(s.last_lap)}.")
        if s.best_lap > 0:
            lines.append(f"Best lap {say_laptime(s.best_lap)}.")
    ref = svc.ref_info or {}
    if ref.get("time"):
        lines.append(f"Reference lap {say_laptime(ref['time'])} ({ref.get('source', 'reference')}"
                     f"{', ' + ref['driver'] if ref.get('driver') else ''}).")
    if snap:
        me = snap["me"]
        lines.append(f"Position {me['place']} of {len(snap['cars'])}, class {me['cls']}, {me['laps']} laps completed, "
                     f"{'in the pits' if me['in_pits'] else 'on track'}, penalties {me['penalties']}.")
        lines.append(f"Fuel {snap['fuel']:.1f} litres of {snap['fuel_cap']:.0f}. Tyres {snap['tyre'] or 'unknown'}.")
        lines.append(f"Rain {snap['raining']:.0%}, track wetness {snap['wetness']:.0%}. Session phase {snap['phase']}"
                     f" (5 green, 6 full course yellow).")
        if w is not None:
            use, togo = w.per_lap(), w.laps_to_go(snap)
            if use:
                lines.append(f"Fuel use {use:.2f} litres a lap, so {snap['fuel'] / use:.1f} laps in the tank.")
            if togo is not None:
                lines.append(f"About {togo:.1f} laps to go.")
            if use and togo is not None:
                from .plan import make_plan, say_plan
                lines.append("Stint plan: " + say_plan(make_plan(snap["me"]["laps"], togo, snap["fuel"], snap["fuel_cap"], use)))
    pit = pit_facts(svc, snap, w)
    if pit:
        lines.append(pit)
    try:
        cond = car_condition((snap or {}).get("car"), snap.get("tyre", "") if snap else "")
    except (TypeError, ValueError, KeyError, AttributeError, IndexError):    # never let it stop an answer
        cond = ""
    if cond:
        lines.append(cond)
    try:
        tw = w.tyre_window.status() if w is not None and getattr(w, "tyre_window", None) is not None else ""
    except (TypeError, ValueError, KeyError, AttributeError, IndexError):    # never let it stop an answer
        tw = ""
    if tw and isinstance(tw, str):
        lines.append(tw)
    try:
        changes = svc.setup_log.facts()
    except Exception:                                  # never let it stop an answer
        changes = ""
    if changes and isinstance(changes, str):
        lines.append(changes)
    sf = getattr(svc, "start_fuel", None)
    if sf is not None:
        try:
            race = svc._race_info() if svc._kind() == "race" else None
        except (AttributeError, TypeError, ValueError):
            race = None
        try:
            line = sf.facts(race)
        except (TypeError, ValueError, KeyError, AttributeError, ZeroDivisionError):    # never let it stop an answer
            line = ""
        if line:
            lines.append(line)
    g = getattr(svc, "gaps", None)
    if g:
        a, b = g[1], g[2]
        lines.append(f"Live gaps: place {g[0]}; car ahead {'%.1f s' % a if a is not None else 'none close'}; "
                     f"car behind {'%.1f s' % b if b is not None else 'none close'}.")
    if snap:
        from .fieldtimes import facts as field_facts
        try:
            ft = field_facts(snap)
        except (TypeError, ValueError, KeyError, AttributeError):    # never let the field's timing stop an answer
            ft = ""
        if ft:
            lines.append(ft)
    if snap and snap.get("end_t", -1) > 0:
        lines.append(f"Time left in the session: {max(0, (snap['end_t'] - snap['t']) / 60):.0f} minutes.")
    coach = getattr(svc, "coach", None)
    if coach is not None and coach.corners:
        lines.append("CORNERS (numbered from the start line, slow corners only; the reference is the driver's best lap):")
        hist = getattr(getattr(svc, "engineer", None), "history", None) or {}
        for c in coach.corners:
            lines.append(corner_line(coach, c, hist.get(c.n) or []))
        try:
            from .landmarks import facts as mark_facts
            bm = mark_facts(svc)
        except Exception:                               # never let it stop an answer
            bm = ""
        if bm:
            lines.append(bm)
    if s is not None:
        extra = []
        if getattr(s, "fuel", -1) >= 0:
            extra.append(f"fuel {s.fuel:.1f} litres")
        if getattr(s, "tyre_temp", ()):
            extra.append("tyre temperatures front left %d, front right %d, rear left %d, rear right %d degrees" % tuple(s.tyre_temp))
        if s.rpm:
            extra.append(f"{s.rpm:.0f} rpm")
        extra.append(f"throttle {s.throttle:.0f} percent, brake {s.brake:.0f} percent, steering {s.steer:+.2f}")
        lines.append("Car right now: " + ", ".join(extra) + ".")
    try:
        from .brakeguide import facts as guide_facts
        guide = guide_facts(svc)
    except Exception:                                   # never let it stop an answer
        guide = ""
    if guide:
        lines.append(guide)
    lap_log = list(getattr(svc, "lap_log", []))
    if lap_log:
        lines.append("Laps this session (lap, time): " + ", ".join(f"{n}: {say_laptime(t)}" for n, t in lap_log[-8:]) + ".")
    if getattr(svc, "last_sectors", None):
        sec = svc.last_sectors
        lines.append("Last lap sector times: " + ", ".join(f"S{i + 1} {v:.2f} s" for i, v in enumerate(
            [sec[0], sec[1] - sec[0], sec[2] - sec[1]])) + ".")
    notes = list(getattr(svc, "notes", []))[:4]
    if notes:
        lines.append("Corner notes from the last lap: " + " | ".join(n.text for n in notes))
    ffb = getattr(svc, "ffb", None)
    if ffb is not None and ffb.stats():
        st = ffb.stats()
        lines.append(f"Force feedback: verdict {st['verdict'].replace('_', ' ')}, clipping {st['clipping_percent']} percent "
                     f"of the time, strongest forces {st['strongest_percent']} percent of full scale.")
    eng = svc.engineer
    me = (getattr(getattr(svc, "cfg", None), "engineer_name", "") or "").strip()
    if me:
        lines.append(f"Your own name, the engineer's, is {me}; never call the driver that.")
    if eng is not None and getattr(eng, "driver", ""):
        lines.append(f"The driver's name is {eng.driver}.")
    mem = getattr(svc, "memory", None)
    if mem is not None:
        extra = mem.facts(s.track if s else "", s.car if s else "")
        if extra:
            lines.append(extra)
    if eng is not None and eng.focus_name:
        lines.append(f"Corner to work on: {eng.focus_name}, {eng.focus_tip}.")
    told = eng.advice.facts() if hasattr(eng, "advice") else ""
    if told:
        lines.append(f"ADVICE GIVEN: {told}.")
    if getattr(getattr(svc, "cfg", None), "brake_calls", True) is False:
        lines.append("The spoken braking calls are off, as the driver asked.")
    wishes = getattr(svc, "wishes", None)
    if wishes is not None and wishes.status():
        lines.append("Features the driver asked for: " + wishes.status())
    if svc.said_text:
        lines.append("Recently said on the radio: " + " | ".join(svc.said_text[-3:]))
    return "\n".join(lines) or "No live data right now (the car is not on track)."


WHEEL_NAMES = ("front left", "front right", "rear left", "rear right")


def car_condition(car: Optional[dict], front_tyre: str = "") -> str:
    """One CAR CONDITION block from the game's own readings (LMU): damage, tyres (compound, temperatures, pressures),
    brakes, virtual energy and the battery. Empty when the game gives none of it."""
    if not car:
        return ""
    out = ["CAR CONDITION:"]
    dents = car.get("dents") or []
    hit = [d for d in dents if d > 0]
    bits = []
    if hit:
        bits.append(f"bodywork damaged at {len(hit)} of 8 places around the car"
                    + (f", {sum(1 for d in hit if d >= 2)} of them heavy" if any(d >= 2 for d in hit) else ", all light"))
    if car.get("parts_off"):
        bits.append("parts have come off the car")
    flat = [WHEEL_NAMES[i] for i, v in enumerate(car.get("flat") or []) if v]
    if flat:
        bits.append("puncture on the " + " and ".join(flat))
    off = [WHEEL_NAMES[i] for i, v in enumerate(car.get("wheel_off") or []) if v]
    if off:
        bits.append("wheel lost: " + " and ".join(off))
    if car.get("overheating"):
        bits.append("the engine is overheating")
    if "dents" in car or "parts_off" in car:
        out.append(("Damage: " + "; ".join(bits) + ".") if bits else "No damage.")
    elif bits:
        out.append("Damage: " + "; ".join(bits) + ".")
    rear = car.get("rear_tyre") or ""
    if front_tyre or rear:
        out.append(f"Tyre compound {front_tyre or 'unknown'} on the front, {rear or 'unknown'} on the rear."
                   if rear and front_tyre and rear != front_tyre else f"Tyre compound {front_tyre or rear}.")
    four = lambda vals, fmt: ", ".join(f"{n} {fmt(v)}" for n, v in zip(WHEEL_NAMES, vals))
    if car.get("tyre_c") and max(car["tyre_c"]) > -100:
        out.append("Tyre temperatures (across the tread): " + four(car["tyre_c"], lambda v: f"{v:.0f} degrees C") + ".")
    if car.get("press_kpa") and max(car["press_kpa"]) > 0:
        out.append("Tyre pressures: " + four(car["press_kpa"], lambda v: f"{v:.0f} kPa ({v * 0.145038:.1f} psi)") + ".")
    if car.get("brake_c") and max(car["brake_c"]) > -100:
        out.append("Brake temperatures: " + four(car["brake_c"], lambda v: f"{v:.0f} degrees C") + ".")
    ve = car.get("ve")
    if ve is not None and 0 < ve <= 1.0:
        out.append(f"Virtual energy left: {ve * 100:.0f} percent.")
    bat = car.get("battery")
    if bat is not None and bat > 0:
        out.append(f"Hybrid battery charge: {bat * 100:.0f} percent.")
    return " ".join(out) if len(out) > 1 else ""


def pit_facts(svc, snap, w) -> str:
    """One PIT STRATEGY block: stops made, the mandatory window, fuel and tyres against the laps to go, the last stop's
    length. Only what is measured; whatever is missing is said to be missing."""
    if not snap:
        return ""
    me = snap["me"]
    out = [f"PIT STRATEGY: {snap.get('stops', 0)} stops made so far."]
    pw = snap.get("pit_window")
    if pw and pw[1] >= 0 and pw[2] >= 0:
        unit = "minutes" if snap.get("end_t", -1) > 0 else "laps"
        out.append(f"Mandatory pit window from {pw[1]} to {pw[2]} {unit} (the game's status code {pw[0]}).")
    elif pw and pw[0] in (-1, 0):
        out.append("No mandatory pit stop in this session.")
    if snap.get("pit_min_s", -1) > 0:
        out.append(f"Minimum stationary time for the mandatory stop {snap['pit_min_s']:.0f} seconds.")
    if snap.get("last_stop_s", -1) > 0 and snap.get("stops", 0) > 0:
        out.append(f"Last stop took {snap['last_stop_s']:.0f} seconds in the pit lane.")
    togo = w.laps_to_go(snap) if w is not None else None
    use = w.per_lap() if w is not None else None
    if not use and snap.get("game_fuel_per_lap", -1) > 0:
        use = snap["game_fuel_per_lap"]
        out.append("Fuel use per lap is the game's own estimate, no lap measured yet.")
    if togo is None:
        out.append("Laps to go are not known yet (no lap time measured, or an open-ended session).")
    else:
        out.append(f"About {togo:.1f} laps to go.")
    if use:
        laps_fuel = snap["fuel"] / use
        out.append(f"Fuel {snap['fuel']:.1f} litres, {use:.2f} litres a lap, so {laps_fuel:.1f} laps of fuel"
                   + (f"; that is {'enough' if laps_fuel >= togo else 'not enough'} to the flag, "
                      f"{abs(laps_fuel - togo):.1f} laps {'spare' if laps_fuel >= togo else 'short'}." if togo is not None else "."))
        out.append(f"Tank capacity {snap['fuel_cap']:.0f} litres.")
    worn = svc.worn_pct(snap) if hasattr(svc, "worn_pct") else None
    if worn:
        avg = sum(worn) / len(worn)
        out.append(f"Tyres {avg:.0f} percent worn on average, worst {max(worn):.0f}, "
                   f"front left {worn[0]:.0f}, front right {worn[1]:.0f}, rear left {worn[2]:.0f}, rear right {worn[3]:.0f}.")
        rate = svc.wear_rate() if hasattr(svc, "wear_rate") else None
        if rate and rate > 0:
            out.append(f"Tyre wear is {rate:.1f} percent a lap on this set"
                       + (f", so about {avg + rate * togo:.0f} percent worn at the flag." if togo is not None else "."))
        else:
            out.append("Tyre wear rate is not measured yet.")
    out.append("Not known to the engineer: the time a stop costs in the pit lane, tyre compound choices and which stops rivals make.")
    try:
        from .pitmenu import fact
        out.append(fact(getattr(svc, "pit_plan", None), getattr(svc, "pit_writer", None) is not None))
    except Exception:                                  # never let it stop an answer
        pass
    return " ".join(out)


def corner_line(coach, c, history: list) -> str:
    """Everything known about one corner: the reference lap's numbers, then the driver's last laps there."""
    rt = getattr(coach, "rt", None)
    parts = [f"Turn {c.n} is a {c.look or 'corner'} at {c.apex:.0f} m into the lap"]
    if c.brake is not None:
        parts.append(f"the reference starts braking {c.apex - c.brake:.0f} m before the apex (at {c.brake:.0f} m) "
                     + (f"with the pedal peaking at {c.brake_peak:.0f} percent" if c.brake_peak else ""))
    if rt is not None:
        parts.append(f"reference minimum speed {rt.at(c.apex)[1]:.0f} km/h")
    if c.gear:
        parts.append(f"reference gear at the slowest point {c.gear}")
    if c.throttle_at is not None:
        parts.append(f"reference gets back on the throttle at {c.throttle_at:.0f} m, {c.throttle_at - c.apex:+.0f} m from the apex")
    if history:
        n = history[-1]
        mine = []
        if n.my_gear:
            mine.append(f"gear {n.my_gear}")
        if n.brake_diff is not None:
            mine.append(f"braked {abs(n.brake_diff):.0f} m {'later' if n.brake_diff > 0 else 'earlier'} than the reference")
        if n.brake_peak is not None:
            mine.append(f"brake peak {n.brake_peak:.0f} percent")
        if n.throttle_diff is not None:
            mine.append(f"back on the throttle {abs(n.throttle_diff):.0f} m {'later' if n.throttle_diff > 0 else 'earlier'}")
        if n.apex_off is not None:
            mine.append(f"{abs(n.apex_off):.1f} m {'inside' if n.apex_off > 0 else 'outside'} the reference line at the apex")
        mine.append(f"{'lost' if n.delta >= 0 else 'gained'} {abs(n.delta):.2f} s through the corner")
        parts.append("driver's last lap: " + ", ".join(mine))
    return "; ".join(p for p in parts if p) + "."


def _clip(text: str) -> str:
    text = " ".join(str(text).split())
    words = text.split()
    if len(words) > MAX_WORDS:
        text = " ".join(words[:MAX_WORDS]).rstrip(",;:") + "."
    return text


def answer(question: str, fact_text: str, client, model: str = "", lookup=None, native_tools: bool = False) -> Answer:
    """Claude's answer: the spoken reply (trimmed to MAX_WORDS) and, if asked for, a job or a note. If Claude did not
    return the JSON, its text is the reply and nothing else happens. With `lookup(request) -> text`, Claude may ask for
    data (tools.py) up to tools.MAX_ROUNDS times before it replies."""
    from . import tools
    from . import ask_tools
    head = [SYSTEM] + ([tools.DESCRIPTION] if lookup is not None else [ask_tools.NATIVE_TOOLS_TEXT] if native_tools else [])
    prompt = "\n\n".join(head + ["Facts:\n" + fact_text, "Driver asks: " + question, "Your reply (JSON):"])
    rounds = 0
    while True:
        r = client.messages.create(model=model, messages=[{"role": "user", "content": prompt}])
        raw = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
        req = tools.parse_request(raw) if lookup is not None else None
        if req is None:
            break
        rounds += 1
        result = lookup(req) if rounds <= tools.MAX_ROUNDS else "No more lookups: reply now with what you have."
        prompt += f"\n\nYou asked: {json.dumps(req)}\nResult: {result}\n\nYour reply (JSON):"
        if rounds > tools.MAX_ROUNDS:
            r = client.messages.create(model=model, messages=[{"role": "user", "content": prompt}])
            raw = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
            break
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        d = json.loads(m.group(0)) if m else None
    except ValueError:
        d = None
    if not isinstance(d, dict) or not str(d.get("reply", "")).strip():
        return Answer(_clip(raw), question=question)
    pick = lambda k: d.get(k) if isinstance(d.get(k), str) and d.get(k).strip() else None
    return Answer(_clip(d["reply"]), d.get("job") if isinstance(d.get("job"), dict) else None, pick("remember"),
                  pick("forget"), question, build=pick("build") if pick("switch") not in SWITCHES else None,
                  command=pick("switch") if pick("switch") in SWITCHES else None)


def handle(path: Path, svc, key: str, client, language: str = "", post=None, model: str = "",
           native_tools: bool = False, wake: bool = False, on_slow=None, check=None) -> Optional[Answer]:
    """(`on_slow()` is called when Claude is needed, which takes a few seconds. `check(text)`: False when the clip was not meant
    for the engineer. `wake`: the clip may start with the engineer's name, which is not part of the question.) clip -> question -> Answer (None when nothing was understood). The clip is always deleted."""
    try:
        question = transcribe(path, key, language, post)
    finally:
        try:
            path.unlink(missing_ok=True)
            path.parent.rmdir()
        except OSError:
            pass
    if check is not None and not check(question):
        return None
    if wake:
        from .ears import strip_wake
        question = strip_wake(question) or question
    if len(question.split()) < 2:
        return None
    better = improve_answer(svc, question)               # first: "keep it", "go back" about what the engineer is trying
    if better:
        return Answer(better, question=question)
    logged = setup_change_answer(svc, question)
    if logged is not None:
        return logged
    eng = getattr(svc, "engineer", None)
    hello = greeting_reply(question, getattr(eng, "driver", "") or getattr(getattr(svc, "cfg", None), "driver_name", "") or "",
                           len(getattr(svc, "qa", []) or []))
    if hello:
        return Answer(hello, question=question)
    guide = brake_guide_answer(svc, question)            # before the spoken calls' switches: "stop showing" is not "stop calling"
    if guide:
        return Answer(guide, question=question)
    look = board_look_answer(svc, question)              # before the switches: "start looking for the boards" is not "start calling" them
    if look:
        return Answer(look, question=question)
    cmd = parse_command(question)
    if cmd:
        return Answer(SWITCHES[cmd], question=question, command=cmd)
    from .setuplab import wants_setup
    if wants_setup(question) and hasattr(svc, "setup_now"):
        return Answer("", question=question, command="setup")
    mark = landmark_answer(svc, question)
    if mark:
        return Answer(mark, question=question)
    pit = pit_answer(svc, question)
    if pit is not None:
        return pit
    quick = quick_answer(svc, question)
    if quick:
        return Answer(quick, question=question)
    if on_slow is not None:
        on_slow()
    from . import tools
    return answer(question, facts(svc) + start_fuel_fact(svc, question) + leader_fact(svc, question)
                  + weather_fact(svc, question) + style_notes(svc), client, model,
                  lookup=None if native_tools else (lambda req: tools.run(svc, req)), native_tools=native_tools)


def improve_answer(svc, question: str) -> Optional[str]:
    """Self-improvement mode by radio (selfimprove.py): on, off, what it is trying, better, go back. None when it is about something else."""
    try:
        from . import selfimprove
        return selfimprove.answer(svc, question)
    except Exception:                                   # never let it stop an answer
        return None


def style_notes(svc) -> str:
    """How this driver likes the answers, learned by self-improvement mode."""
    try:
        t = svc.tuning.notes()
    except AttributeError:
        return ""
    return "\n" + t if isinstance(t, str) and t else ""


def landmark_answer(svc, question: str) -> Optional[str]:
    """"Turn three, brake at the marshal post", "no boards at turn five", "forget the landmark at turn three": kept per track and
    confirmed here without Claude (landmarks.py). None when the question is about something else, or on a fault."""
    try:
        from . import landmarks
        return landmarks.answer(svc, question)
    except Exception:                                   # never let it stop an answer
        return None


def board_look_answer(svc, question: str) -> Optional[str]:
    """"Look for the braking boards", "stop taking pictures": done here without Claude (boardlook.py). None when the question is about
    something else, or on a fault."""
    try:
        from . import boardlook
        return boardlook.answer(svc, question)
    except Exception:                                   # never let it stop an answer
        return None


def setup_change_answer(svc, question: str) -> Optional[Answer]:
    """"I changed my wing to six": logged and compared later (setupchange.py), answered here without Claude. None when it is
    about something else. Never raises: a fault here leaves it to Claude."""
    try:
        reply = svc.heard_setup_change(question)
    except Exception:
        return None
    return Answer(reply, question=question) if isinstance(reply, str) and reply else None


def pit_answer(svc, question: str) -> Optional[Answer]:
    """A change to the next pit stop's plan ("forty litres, mediums, all four, box on lap 30") or a request to read it
    back, answered here without Claude (pitmenu.py). The plan is kept on the service; later calls change only what
    they name. None when the question is about something else. Never raises: a fault here leaves it to Claude."""
    try:
        from . import pitmenu
        snap = getattr(svc, "snap", None)
        new = pitmenu.parse(question)
        if new is None:
            if pitmenu.wants_read_back(question):
                return Answer(pitmenu.read_back(getattr(svc, "pit_plan", None), snap), question=question)
            return None
        w = getattr(svc, "watch", None)
        use = w.per_lap() if w is not None else None
        if not use and snap and snap.get("game_fuel_per_lap", -1) > 0:
            use = snap["game_fuel_per_lap"]
        togo = w.laps_to_go(snap) if w is not None and snap else None
        old = getattr(svc, "pit_plan", None)
        plan = pitmenu.resolve(old.merged(new) if old is not None else new, snap, use, togo)
        svc.pit_plan = plan
        return Answer(pitmenu.confirm(plan, snap, getattr(svc, "pit_writer", None)), question=question)
    except Exception:                                   # never let the pit plan stop an answer
        return None


def brake_guide_answer(svc, question: str) -> Optional[str]:
    """"Show / hide the braking guide": done here without Claude (brakeguide.py). None when it is about something else, or on a fault."""
    try:
        from . import brakeguide
        return brakeguide.answer(svc, question)
    except Exception:                                   # never let it stop an answer
        return None


def leader_fact(svc, question: str) -> str:
    """When the driver asks about the leader or sectors, where they lose time to the class leader (sectors from the
    game's timing, corners from the leader's recorded lap). '' otherwise, to keep the prompt short."""
    if not LEADER_Q.search(question or ""):
        return ""
    try:
        from .leadergap import report
        txt = report(svc)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError):    # never let it stop an answer
        txt = ""
    try:
        from .leaderpace import report as corners_report
        corners = corners_report(svc)
    except Exception:                                   # never let it stop an answer
        corners = ""
    return "".join("\n" + t for t in (txt, corners) if t)


def weather_fact(svc, question: str) -> str:
    """When the driver asks about rain, the forecast or the track wetness: the rain so far, the wetness trend and the
    forecast if the game gives one (weather.report). '' otherwise, to keep the prompt short."""
    if not WEATHER_Q.search(question or ""):
        return ""
    try:
        from .weather import report
        txt = report(getattr(svc, "weather", None), getattr(svc, "snap", None))
    except (TypeError, ValueError, KeyError, AttributeError, IndexError, ZeroDivisionError):    # never let it stop an answer
        return ""
    return "\n" + txt if txt else ""


def start_fuel_fact(svc, question: str) -> str:
    """When the driver asks about fuel and names a race length ("45 minute race", "20 laps"), the start fuel for it,
    worked out here so Claude only has to say it."""
    sf = getattr(svc, "start_fuel", None)
    if sf is None or not re.search(r"\b(fuel|litres?|liters?)\b", question, re.I):
        return ""
    try:
        from .startfuel import race_length
        laps, minutes = race_length(question)
        if not laps and not minutes:
            return ""
        need = sf.need(laps, minutes)
    except (TypeError, ValueError, KeyError, AttributeError, ZeroDivisionError):
        return ""
    if need is None:
        return ("\nThe race length the driver gave: " + (f"{laps:.0f} laps" if laps else f"{minutes:.0f} minutes")
                + ". No clean qualifying or practice lap measured yet, so the start fuel cannot be worked out.")
    return "\nFor the race length the driver gave: " + need.fact()
