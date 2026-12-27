"""A new car setup after practice or qualifying (Le Mans Ultimate).

While the driver runs practice or qualifying, each lap's tyre temperatures (across the tread: left, centre, right),
pressures, brake temperatures and fuel and virtual-energy use are collected from the live data (SetupLab). When the
session ends, the driver has been out of the car for a while, or the driver asks on the radio ("update my setup"),
Claude is given that data, the driver's notes and the current setup file and proposes a few small changes. They are
checked here (only settings the file shows as adjustable, at most MAX_STEP clicks, at most MAX_CHANGES) and written to a
NEW setup file next to the old one (the old file is never changed); the engineer says what changed on the radio and the
driver loads it in the garage.

Nothing is sent to the game. The index of a setting in a .svm file counts up from the setting's minimum in fixed
steps (rFactor's (min, step, count) ranges), so a higher index is a higher value; the text after `//` is what the game
wrote for the old index and is replaced by a note, since only the game knows the new one (it rewrites it on save)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Optional

MIN_LAPS = 3                 # timed laps in a session before a setup is worked out
IDLE_S = 45.0                # out of the car this long after a session's laps: the run is over
MAX_STEP = 2
MAX_CHANGES = 4
LOCKED = ("n/a", "non-adjustable", "fixed", "detached", "standard")
NEVER = {"VehicleClassSetting", "UpgradeSetting", "Notes", "Symmetric", "FuelSetting", "FuelCapacitySetting",
         "VirtualEnergySetting", "NumPitstopsSetting", "Pitstop1Setting", "Pitstop2Setting", "Pitstop3Setting",
         "SteerLockSetting", "RevLimitSetting", "GearAutoUpShiftSetting", "GearAutoDownShiftSetting",
         "HandfrontbrakePressSetting", "HandbrakePressSetting", "EngineMixtureSetting"}
CORNERS = ("FRONTLEFT", "FRONTRIGHT", "REARLEFT", "REARRIGHT")
MIRROR = {"FRONTLEFT": "FRONTRIGHT", "FRONTRIGHT": "FRONTLEFT", "REARLEFT": "REARRIGHT", "REARRIGHT": "REARLEFT"}
WHEELS = ("front left", "front right", "rear left", "rear right")


def session_kind(n) -> str:
    """rFactor/LMU session number: 0 test day, 1-4 practice, 5-8 qualifying, 9 warm-up, 10-13 race."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    return "practice" if 0 <= n <= 4 else "qualify" if 5 <= n <= 8 else "warmup" if n == 9 else "race" if n >= 10 else ""


# ---- the data of one run --------------------------------------------------------------------------------------------
class SetupLab:
    """Per-lap averages of the car's condition during practice or qualifying, from the once-a-second race snapshot."""

    def __init__(self):
        self.session = None
        self.laps: dict = {}
        self.track = self.car = ""
        self.last_seen = 0.0
        self.handled = False                 # a setup was already made from this run

    def reset(self) -> None:
        self.laps, self.handled = {}, False

    def add(self, snap: Optional[dict], speed_kmh: float, now: float, track: str = "", car: str = "") -> Optional[str]:
        """One reading. Returns "finished" when a practice or qualifying run worth a setup has just ended (the session
        changed), else None. `snap` None: not in the car."""
        if not snap:
            return None
        self.last_seen = now
        key = (snap.get("session"), track, car)
        ended = None
        if self.session is not None and key != self.session:
            ended = "finished" if self.ready() else None
            if ended:
                self._ended = (self.summary(), self.track, self.car, self.kind)
            self.reset()
        if self.session != key:
            self.session, self.kind, self.track, self.car = key, session_kind(snap.get("session")), track, car
        if self.kind not in ("practice", "qualify") or snap["me"].get("in_pits") or speed_kmh < 60:
            return ended
        c = snap.get("car") or {}
        lap = int(snap.get("lap") or 0)
        a = self.laps.get(lap)
        if a is None:
            a = self.laps[lap] = {"n": 0, "lcr": [[0.0, 0.0, 0.0] for _ in range(4)], "press": [0.0] * 4,
                                  "brake_max": [0.0] * 4, "fuel0": snap.get("fuel"), "ve0": c.get("ve")}
        if c.get("tyre_lcr") and c.get("press_kpa"):
            a["n"] += 1
            for i in range(4):
                for k in range(3):
                    a["lcr"][i][k] += c["tyre_lcr"][i][k]
                a["press"][i] += c["press_kpa"][i]
                if c.get("brake_c"):
                    a["brake_max"][i] = max(a["brake_max"][i], c["brake_c"][i])
        return ended

    def idle_finished(self, now: float) -> bool:
        """Out of the car for IDLE_S after enough laps: the run is over (back to the garage)."""
        return (not self.handled and self.ready() and self.last_seen > 0 and now - self.last_seen > IDLE_S)

    def good_laps(self) -> list:
        return sorted(k for k, a in self.laps.items() if a["n"] >= 20)

    def ready(self) -> bool:
        return len(self.good_laps()) >= MIN_LAPS

    def summary(self) -> dict:
        """Averages over the good laps (the first lap of the run, an out lap, is left out when there are enough)."""
        laps = self.good_laps()
        if len(laps) > MIN_LAPS:
            laps = laps[1:]
        n = sum(self.laps[k]["n"] for k in laps) or 1
        lcr = [[round(sum(self.laps[k]["lcr"][i][j] for k in laps) / n, 1) for j in range(3)] for i in range(4)]
        press = [round(sum(self.laps[k]["press"][i] for k in laps) / n, 1) for i in range(4)]
        brake = [round(max(self.laps[k]["brake_max"][i] for k in laps)) for i in range(4)]
        use_f, use_v = [], []
        for k in laps:
            nxt = self.laps.get(k + 1)
            if not nxt:
                continue
            for key, out in (("fuel0", use_f), ("ve0", use_v)):
                a, b = self.laps[k].get(key), nxt.get(key)
                if a is not None and b is not None and 0 < a - b < (60 if key == "fuel0" else 0.5):
                    out.append(a - b)
        return {"laps": len(laps), "tyre_lcr_c": lcr, "press_kpa": press, "brake_max_c": brake,
                "fuel_per_lap": round(sum(use_f) / len(use_f), 2) if use_f else None,
                "ve_per_lap_pct": round(100 * sum(use_v) / len(use_v), 1) if use_v else None}


def describe(summary: dict) -> str:
    """The run's data in words for Claude. Tread temperatures are given inside / middle / outside (left wheels' outside
    is their left edge)."""
    lines = [f"Laps used: {summary['laps']}."]
    for i, w in enumerate(WHEELS):
        l, c, r = summary["tyre_lcr_c"][i]
        inner, outer = (r, l) if i in (0, 2) else (l, r)
        lines.append(f"{w}: tread inside {inner:.0f} C, middle {c:.0f} C, outside {outer:.0f} C; pressure "
                     f"{summary['press_kpa'][i]:.0f} kPa ({summary['press_kpa'][i] * 0.145038:.1f} psi); brake peak "
                     f"{summary['brake_max_c'][i]:.0f} C.")
    if summary.get("fuel_per_lap"):
        lines.append(f"Fuel {summary['fuel_per_lap']:.2f} litres a lap.")
    if summary.get("ve_per_lap_pct"):
        lines.append(f"Virtual energy {summary['ve_per_lap_pct']:.1f} percent a lap.")
    return "\n".join(lines)


# ---- the setup file ---------------------------------------------------------------------------------------------------
LINE = re.compile(r"^(\w+Setting)=(-?\d+)(//.*)?$")


def parse_svm(text: str) -> dict:
    """{(section, key): {"index": int, "text": str, "line": int}} for every setting line."""
    out, sec = {}, ""
    for i, line in enumerate(text.splitlines()):
        m = re.match(r"^\[(\w+)\]", line.strip())
        if m:
            sec = m.group(1)
            continue
        m = LINE.match(line.strip())
        if m:
            out[(sec, m.group(1))] = {"index": int(m.group(2)), "text": (m.group(3) or "//")[2:].strip(), "line": i}
    return out


def adjustable(params: dict) -> dict:
    return {k: v for k, v in params.items() if k[1] not in NEVER and v["text"]
            and not any(v["text"].lower().startswith(x) for x in LOCKED)}


def vehicle_class(text: str) -> str:
    m = re.search(r'VehicleClassSetting="([^"]*)"', text)
    return m.group(1) if m else ""


def _tokens(s: str) -> set:
    return {t for t in re.split(r"[^a-z0-9]+", s.lower()) if t and t not in ("gt3", "lmgt3", "evo", "wec2025", "the")}


def find_setup(settings_dir: Path, car: str) -> Optional[Path]:
    """The setup the driver most likely runs: the newest .svm (not one of ours) whose car matches."""
    want = _tokens(car)
    best = None
    for p in settings_dir.rglob("*.svm"):
        if "-SR" in p.stem:
            continue
        try:
            vc = vehicle_class(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if len(want & _tokens(vc)) >= min(2, len(want)) and (best is None or p.stat().st_mtime > best.stat().st_mtime):
            best = p
    return best


PROMPT = (
    "You are the race engineer of a Le Mans Ultimate driver. The driver just finished a {kind} run in the {car} at "
    "{track}. Propose a few small setup changes for the next run from the data below, as a real GT engineer would: "
    "tyre tread temperatures (inside hotter than outside by about 5 to 10 C is a good camber; more spread: less negative "
    "camber, flat or outside hotter: more negative), pressures (the lowest index is the minimum allowed), brake "
    "temperatures (brake ducts), balance from the driver's notes (anti-roll bars, rear wing, brake bias, ABS/TC maps). "
    "Change only settings that the data or the driver's notes give a reason for; no change is a valid answer.\n\n"
    "A setting's index counts up from its minimum, so a higher index is a higher value (more rear brake bias, a "
    "stiffer bar, a higher pressure, less negative camber, more wing). Use at most {maxc} changes, each at most {step} "
    "index steps from now. The setup is {sym}.\n\n"
    "Answer with ONE JSON object and nothing else: {{\"changes\": [{{\"section\": \"SUSPENSION\", \"key\": "
    "\"FrontAntiSwaySetting\", \"to\": 2, \"why\": \"a few words\"}}], \"say\": \"<what you tell the driver on the "
    "radio: the changes in plain words, under 45 words>\"}}\n\n"
    "Run data:\n{data}\n\nDriver's notes:\n{notes}\n\nAdjustable settings now (section, key = index // the game's text "
    "for it):\n{settings}"
)


def ask_claude(client, summary: dict, params: dict, kind: str, car: str, track: str, notes: str, symmetric: bool) -> dict:
    adj = adjustable(params)
    settings = "\n".join(f"[{s}] {k} = {v['index']} // {v['text']}" for (s, k), v in adj.items())
    prompt = PROMPT.format(kind=kind or "practice", car=car, track=track, maxc=MAX_CHANGES, step=MAX_STEP,
                           sym="symmetric (left and right corners are set together)" if symmetric else "not symmetric",
                           data=describe(summary), notes=notes or "none", settings=settings)
    r = client.messages.create(model="", messages=[{"role": "user", "content": prompt}])
    raw = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def check(proposal: dict, params: dict, symmetric: bool) -> list:
    """The proposed changes that are allowed: known adjustable settings, a real change, within MAX_STEP, index >= 0.
    In a symmetric setup a corner's change is made on its mirror too."""
    adj, out, seen = adjustable(params), [], set()
    for ch in (proposal.get("changes") or [])[:MAX_CHANGES]:
        if not isinstance(ch, dict):
            continue
        key = (str(ch.get("section", "")).upper(), str(ch.get("key", "")))
        try:
            to = int(ch.get("to"))
        except (TypeError, ValueError):
            continue
        if key not in adj or key in seen:
            continue
        now = adj[key]["index"]
        if to == now or to < 0 or abs(to - now) > MAX_STEP:
            continue
        seen.add(key)
        out.append({"section": key[0], "key": key[1], "from": now, "to": to, "was": adj[key]["text"],
                    "why": str(ch.get("why", ""))[:120]})
        if symmetric and key[0] in MIRROR:
            mk = (MIRROR[key[0]], key[1])
            if mk in adj and mk not in seen:
                seen.add(mk)
                out.append({"section": mk[0], "key": mk[1], "from": adj[mk]["index"], "to": to, "was": adj[mk]["text"],
                            "why": "mirror of " + key[0].lower()})
    return out


def write_setup(src: Path, text: str, changes: list, note: str) -> Path:
    """A new file beside `src` (`<name>-SR<n>.svm`) with the changes and a note; `src` is not touched."""
    lines = text.splitlines()
    params = parse_svm(text)
    for ch in changes:
        p = params[(ch["section"], ch["key"])]
        lines[p["line"]] = f"{ch['key']}={ch['to']}//StintRadio: was {ch['from']} ({ch['was']})"
    stamp = time.strftime("%Y-%m-%d %H:%M")
    for i, line in enumerate(lines):
        if line.startswith("Notes="):
            old = line[len("Notes="):].strip().strip('"')
            body = f"StintRadio {stamp}: {note} | based on {src.stem}. {old}".replace('"', "'")[:900]
            lines[i] = f'Notes="{body}"'
            break
    n = 1
    while (src.parent / f"{src.stem}-SR{n}.svm").exists():
        n += 1
    dst = src.parent / f"{src.stem}-SR{n}.svm"
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dst


def make(summary: dict, src: Path, client, kind: str, car: str, track: str, notes: str = "") -> dict:
    """The whole step: ask, check, write. Returns {"file": Path|None, "changes": [...], "say": str}."""
    text = src.read_text(encoding="utf-8", errors="replace")
    params = parse_svm(text)
    sym = bool(re.search(r"^Symmetric=1", text, re.M))
    prop = ask_claude(client, summary, params, kind, car, track, notes, sym)
    changes = check(prop, params, sym)
    if not changes:
        return {"file": None, "changes": [], "say": "I looked at the run and would keep the setup as it is."}
    say = str(prop.get("say") or "").strip() or "Setup changes: " + ", ".join(
        f"{c['key'].replace('Setting', '')} {c['from']} to {c['to']}" for c in changes if "mirror" not in c["why"])
    dst = write_setup(src, text, changes, "; ".join(f"{c['key']} {c['from']}->{c['to']}" for c in changes
                                                    if "mirror" not in c["why"]))
    say = f"{say} Saved as {dst.stem}, load it in the garage and check the values."
    return {"file": dst, "changes": changes, "say": say}


SETUP_Q = re.compile(r"\b(update|change|improve|fix|make|build|work out|suggest|new)\b.{0,25}\b(set ?up|setup)\b"
                     r"|\b(set ?up|setup)\b.{0,15}\b(changes?|update|for the (race|next))\b", re.I)


def wants_setup(text: str) -> bool:
    """"Update my setup", "make me a new setup for the race", "any setup changes?"."""
    return bool(SETUP_Q.search(text or ""))
