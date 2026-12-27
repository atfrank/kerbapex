"""The native overlay's picture as raw pixels with a see-through background, for a browser source in OBS (the Studio videos).

It is the same scene the overlay window draws (overlay_scene, drawn with GDI+), so a video shows exactly what the window shows
over the game. One Model keeps the cars moving smoothly between requests.
"""
from __future__ import annotations

import threading
import time
from typing import Optional

from . import overlay_scene as sc
from .overlay_gdip import Canvas
from .overlay_window import clamp_size


class FrameMaker:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model = sc.Model()
        self.canvas: Optional[Canvas] = None
        self.last = time.monotonic()
        self.polled = self.track_polled = -1e9         # when StintRadio was last asked: once a second, like the overlay window does

    def close(self) -> None:
        with self.lock:
            if self.canvas:
                self.canvas.close()
                self.canvas = None

    def frame(self, get_race, get_track, state: dict, w: int, h: int) -> tuple:
        """One frame (width, height, premultiplied BGRA bytes, nothing-to-show): `get_race` reads /api/race, `get_track` reads /api/track, `state` is
        /api/overlay. They are asked about once a second: asking at every frame would keep the engineer from its own work."""
        w, h = clamp_size(w, h)
        now = time.monotonic()
        with self.lock:
            m = self.model
            if now - self.polled >= 1.0:
                self.polled = now
                m.apply(get_race(), now)
            if now - self.track_polled >= 3.0 and (m.wants_track() or (m.track is None and m.map_id)):
                self.track_polled = now
                m.set_track(get_track() or {})
            m.step(min(0.25, now - self.last), now)
            self.last = now
            if self.canvas is None or (self.canvas.w, self.canvas.h) != (w, h):
                if self.canvas:
                    self.canvas.close()
                self.canvas = Canvas(w, h)
            brand, border = state.get("brand", True), state.get("border", False)
            key = (w, h, (m.track or {}).get("id"), brand, border)
            self.canvas.paint(key, sc.static_items(w, h, m.track, brand, border), sc.dynamic_items(m, w, h, state.get("theme", "dark")))
            blank = m.track is None and m.me is None          # no reading yet (a replay shows no cars before its race starts): draw nothing
            return w, h, (bytes(w * h * 4) if blank else self.canvas.pixels()), blank
