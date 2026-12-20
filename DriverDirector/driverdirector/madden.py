"""Madden mode: turn a Game Bar recording of a Madden game into a condensed game (every snap, no play-calling
screens, huddle close-ups, stadium fly-overs or loading) and upload it as a YouTube draft.

Madden gives no telemetry, so the cut is found from the picture: two frames a second, shrunk to 48x27, measured for
  * turf    - the share of the picture (score bug and top HUD left out) that is the field's olive green,
  * low     - how bright the lower half is: the play-call screen lays a dark panel over it,
  * motion  - how much the frame changed since the one before (players set at the line barely move).
A frame is live when turf >= 0.35 and low >= 45. Live frames make segments (gaps under 3 s closed, segments under 5 s
dropped, 0.5 s kept either side but never into a menu frame), and still stretches inside a segment longer than 3 s are cut down to 1.5 s.
Measured on Madden NFL 27 captures (2026-12-19): play-call screens read low 20-41, fly-overs and huddle close-ups
turf 0-0.28, live snaps turf 0.48-0.95."""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import compose
from .config import YouTubeSettings, data_dir

W, H, FPS = 48, 27, 2
TURF, LOW = 0.35, 45                 # live-frame thresholds
GAP, MIN_SEG, PRE, POST = 3.0, 5.0, 0.5, 0.5
MENU_LOW = 45                        # lower half this dark: the play-call panel is up
STILL, STILL_RUN, STILL_KEEP = 4.0, 3.0, 1.5
OUT_FPS = 60

# Game Bar records about 10 Mbit/s: the race encoders' 90 Mbit/s would only make the file bigger.
ENCODERS: dict[str, list[str]] = {
    "h264_amf": ["-c:v", "h264_amf", "-quality", "quality", "-rc", "vbr_peak", "-b:v", "16M", "-maxrate", "24M",
                 "-pix_fmt", "yuv420p"],
    "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "21", "-b:v", "16M", "-maxrate", "24M",
                   "-pix_fmt", "yuv420p"],
    "libx264": ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "24M", "-bufsize", "48M",
                "-pix_fmt", "yuv420p"],
}


def is_turf(r: int, g: int, b: int) -> bool:
    return g >= r - 2 and g > b + 15 and g > 40


def frame_features(cur: bytes, prev: Optional[bytes]) -> tuple[float, int, float]:
    """(turf share, lower-half brightness, motion) of one 48x27 RGB frame."""
    turf = 0
    for o in range(3 * W * 3, 24 * W * 3, 3):        # rows 3..23: no top HUD, no score bug
        if is_turf(cur[o], cur[o + 1], cur[o + 2]):
            turf += 1
    lo0, lo1 = 13 * W * 3, 24 * W * 3
    low = sum(cur[lo0:lo1]) / (lo1 - lo0)
    motion = sum(abs(x - y) for x, y in zip(cur, prev)) / len(cur) if prev else 0.0
    return round(turf / (21 * W), 3), round(low), round(motion, 1)


def cache_path(video: str) -> Path:
    p = data_dir() / "madden"
    p.mkdir(parents=True, exist_ok=True)
    st = Path(video).stat()
    return p / f"{Path(video).stem}-{st.st_size}.json"


def analyse(video: str, progress: Callable[[float], None] = lambda f: None) -> list[list[float]]:
    """[t, turf, low, motion] for every half second of the video (cached by name and size)."""
    cp = cache_path(video)
    if cp.is_file():
        return json.loads(cp.read_text())
    length = compose.probe_duration(video)
    cmd = [compose.ffmpeg_bin(), "-v", "error", "-i", video, "-vf", f"fps={FPS},scale={W}:{H}:flags=area",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    rows, n, i, prev = [], W * H * 3, 0, None
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        rows.append([i / FPS, *frame_features(b, prev)])
        prev, i = b, i + 1
        if i % 600 == 0 and length:
            progress(min(1.0, i / FPS / length))
    if p.wait() or not rows:
        raise RuntimeError(f"could not read the video: {video}")
    cp.write_text(json.dumps(rows))
    return rows


def segments(rows: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
    """The stretches to keep, in seconds of the source."""
    step = 1 / FPS
    runs: list[list[float]] = []
    for t, turf, low, _m in rows:
        if turf >= TURF and low >= LOW:
            if runs and t - runs[-1][1] <= GAP:
                runs[-1][1] = t
            else:
                runs.append([t, t])
    end = rows[-1][0] + step if rows else 0.0
    keep: list[list[float]] = []
    menu = [t for t, _tu, low, _m in rows if low < MENU_LOW]
    for a, b in runs:
        if b - a < MIN_SEG:
            continue
        before = max([t + step for t in menu if t < a] or [0.0])     # padding never reaches into a menu
        after = min([t - step for t in menu if t > b] or [end])         # the menu slides in over the sample before
        a, b = max(0.0, before, a - PRE), min(end, after, b + step + POST)
        if keep and a <= keep[-1][1]:
            keep[-1][1] = max(keep[-1][1], b)
        else:
            keep.append([a, b])
    # cut long still stretches (players set at the line, waiting) down to STILL_KEEP, keeping their end
    out: list[tuple[float, float]] = []
    motion = {round(t * FPS): m for t, _tu, _lo, m in rows}
    for a, b in keep:
        cur = a
        still_from = None
        t = a
        while t < b:
            m = motion.get(round(t * FPS), 99.0)
            if m < STILL:
                if still_from is None:
                    still_from = t
            else:
                if still_from is not None and t - still_from > STILL_RUN:
                    if still_from > cur:
                        out.append((cur, still_from))
                    cur = t - STILL_KEEP
                still_from = None
            t += step
        if still_from is not None and b - still_from > STILL_RUN:
            b = still_from + STILL_KEEP
        if b - cur >= 1.0:
            out.append((round(cur, 2), round(b, 2)))
    return out


BUG_STEP = 5.0                       # seconds between score-bug samples
BUG_GREY = ((500, 520), (1010, 1025))  # the score bug's grey panel (1080p x ranges, rows 1040-1070)
BUG_HOME, BUG_AWAY = (1040, 1250), (260, 470)   # the right-hand (home) and left-hand (away) team colour boxes


def _box(b: bytes, x0: int, x1: int, y0: int = 32, y1: int = 72) -> tuple[int, int, int]:
    acc, n = [0, 0, 0], 0
    for y in range(y0, y1, 2):
        for x in range(x0, x1, 4):
            o = (y * 1920 + x) * 3
            acc[0] += b[o]; acc[1] += b[o + 1]; acc[2] += b[o + 2]; n += 1
    return acc[0] // n, acc[1] // n, acc[2] // n


def bug_samples(video: str) -> list[tuple[float, tuple, tuple]]:
    """(t, away colour, home colour) every BUG_STEP s where the score bug is on screen (cached)."""
    cp = cache_path(video).with_suffix(".bug.json")
    if cp.is_file():
        return [(t, tuple(a), tuple(h)) for t, a, h in json.loads(cp.read_text())]
    cmd = [compose.ffmpeg_bin(), "-v", "error", "-i", video, "-vf",
           f"fps=1/{BUG_STEP},scale=1920:1080,crop=1920:80:0:1000", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n, i, out = 1920 * 80 * 3, 0, []
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        if all(min(_box(b, x0, x1, 40, 70)) > 170 for x0, x1 in BUG_GREY):
            out.append((i * BUG_STEP, _box(b, *BUG_AWAY), _box(b, *BUG_HOME)))
        i += 1
    p.wait()
    cp.write_text(json.dumps(out))
    return out


def _far(c1, c2, limit: int = 45) -> bool:
    return sum((a - b) ** 2 for a, b in zip(c1, c2)) ** 0.5 > limit


def games(video: str, samples: Optional[list] = None) -> list[tuple[float, float]]:
    """Where each game in the recording starts and ends: a new game is when either team's colour box on the score
    bug changes and stays changed for three samples. (Two games in a row against the same team are not told apart.)"""
    samples = bug_samples(video) if samples is None else samples
    if not samples:
        return [(0.0, compose.probe_duration(video))]
    starts, cur = [0], (samples[0][1], samples[0][2])
    for i in range(1, len(samples)):
        nxt = samples[i:i + 3]
        if len(nxt) == 3 and all(_far(a, cur[0]) or _far(h, cur[1]) for _t, a, h in nxt) and \
                not any(_far(a, nxt[0][1]) or _far(h, nxt[0][2]) for _t, a, h in nxt):
            starts.append(i)
            cur = (samples[i][1], samples[i][2])
    bounds = [0.0] + [(samples[s - 1][0] + samples[s][0]) / 2 for s in starts[1:]] + [float("inf")]
    return list(zip(bounds[:-1], bounds[1:]))


def split(segs: Sequence[tuple[float, float]], spans: Sequence[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """The kept stretches of each game."""
    return [[(max(a, s), min(b, e)) for a, b in segs if min(b, e) - max(a, s) >= 1.0] for s, e in spans]


def recorded_at(video: str) -> Optional[datetime]:
    """Game Bar names a clip "<Game> YYYY-MM-DD HH-MM-SS.mp4"."""
    m = re.search(r"(\d{4}-\d{2}-\d{2}) (\d{2})-(\d{2})-(\d{2})", Path(video).stem)
    return datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}:{m.group(4)}", "%Y-%m-%d %H:%M:%S") if m else None


def _day(d: datetime) -> str:
    return f"{d.day} {d:%B %Y}"


def title_lines(video: str, matchup: str = "") -> list[str]:
    d = recorded_at(video)
    return [x for x in ("Madden NFL 27", matchup or "Condensed game", _day(d) if d else "") if x]


def piece_command(video: str, a: float, b: float, out: str, encoder: str = "libx264", title: Sequence[str] = (),
                  first: bool = False, last: bool = False, height: int = 1080, fade_s: float = 1.0) -> list[str]:
    """One kept stretch of the source, re-timed to a steady 60 fps, its sound faded over 40 ms at both ends so the
    cuts do not click. The first piece carries the title and fades up from black; the last fades out."""
    d = b - a
    vf = [f"fps={OUT_FPS}", "setpts=PTS-STARTPTS"]
    af = ["aresample=48000", "asetpts=PTS-STARTPTS", f"afade=t=in:d={fade_s if first else 0.04:.2f}",
          f"afade=t=out:st={max(0.0, d - (fade_s + 0.5 if last else 0.04)):.3f}:d={fade_s + 0.5 if last else 0.04:.2f}"]
    if first:
        t = compose._title_filters(title, compose._font(), 0.5, min(6.0, d - 0.5), height)
        vf += ([t] if t else []) + [f"fade=t=in:st=0:d={fade_s:.2f}"]
    if last:
        vf.append(f"fade=t=out:st={max(0.0, d - fade_s - 0.5):.3f}:d={fade_s + 0.5:.2f}")
    return [compose.ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", video,
            "-vf", ",".join(vf), "-af", ",".join(af)] + ENCODERS[encoder] + \
        ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-video_track_timescale", "90000", out]


def render(video: str, segs: Sequence[tuple[float, float]], out: str, title: Sequence[str] = (),
           progress: Callable[[float], None] = lambda f: None, encoders: Sequence[str] = ()) -> str:
    """Cut every stretch on its own (a filter selecting 100+ stretches at once runs ffmpeg out of memory), then join
    the pieces without re-encoding. The pieces are removed afterwards."""
    if not segs:
        raise RuntimeError("nothing to keep: no gameplay found in the recording")
    outp = Path(out)
    work = outp.parent / f".{outp.stem}.pieces"
    work.mkdir(parents=True, exist_ok=True)
    total, done = sum(b - a for a, b in segs), 0.0
    h = compose.probe_size(video)[1] or 1080
    encs = list(encoders or compose.available_encoders())
    pieces = []
    for i, (a, b) in enumerate(segs):
        p = work / f"{i:04d}.mp4"
        last_err = ""
        for enc in encs:                              # the first encoder that works is kept for the rest
            try:
                compose.run(piece_command(video, a, b, str(p), enc, title, i == 0, i == len(segs) - 1, h))
                encs = [enc]
                break
            except RuntimeError as e:
                last_err = f"[{enc}] {str(e)[-400:]}"
        else:
            raise RuntimeError(f"could not cut {a:.1f}-{b:.1f} s:\n{last_err}")
        pieces.append(p)
        done += b - a
        progress(done / total)
    lst = work / "pieces.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in pieces), encoding="utf-8")
    compose.run([compose.ffmpeg_bin(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                 "-c", "copy", "-movflags", "+faststart", str(outp)])
    for p in pieces + [lst]:
        p.unlink(missing_ok=True)
    work.rmdir()
    return out

def draft(video: str, segs: Sequence[tuple[float, float]], cfg: YouTubeSettings, matchup: str = "") -> dict:
    d = recorded_at(video)
    when = f" on {_day(d)}" if d else ""
    total = sum(b - a for a, b in segs)
    title = " | ".join(x for x in (f"{matchup} condensed game" if matchup else "Condensed game", "Madden NFL 27") if x)
    desc = (f"Every snap of a Madden NFL 27 game played{when}, with the play-calling screens, huddles and loading "
            f"cut out ({compose.probe_duration(video) / 60:.0f} minutes of recording, {total / 60:.0f} minutes here).\n\n"
            "Made with DriverDirector.")
    if cfg.description_extra:
        desc += "\n\n" + cfg.description_extra
    return {"title": title[:100], "description": desc.replace("<", "").replace(">", ""),
            "tags": ["Madden NFL 27", "Madden 27", "Madden", "NFL", "condensed game", "gameplay"],
            "length": round(total)}
