"""The native overlay's picture for a video: raw pixels over HTTP, nothing drawn until there is a reading."""
import struct
import sys

import pytest

from stintradio.config import Settings

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the overlay is drawn with Windows' GDI+")


def test_blank_until_there_is_a_reading(monkeypatch, tmp_path):
    monkeypatch.setenv("KERBAPEX_VIDEO", "1")
    from fastapi.testclient import TestClient
    from stintradio import server
    c = TestClient(server.create_app(Settings()))
    r = c.get("/api/overlay.bgra?w=400&h=260")
    assert r.status_code == 200 and r.headers["x-blank"] == "1" and len(r.content) == 400 * 260 * 4 and not any(r.content)
    assert "canvas" in c.get("/overlay_native").text


def test_cars_are_found_by_name_when_a_replay_reports_none():
    from stintradio import r3e_reader as R
    b = bytearray(R.SIZE)
    struct.pack_into("<i", b, R.O["num_cars"], 0)
    for k, name in enumerate(("A. Hartley", "B. Smith")):
        b[R.DRIVERS_AT + k * R.RECORD:R.DRIVERS_AT + k * R.RECORD + len(name)] = name.encode()
    r = object.__new__(R.R3EReader)
    r.classes = {}
    assert [c["name"] for c in R.R3EReader._cars(r, bytes(b))] == ["A. Hartley", "B. Smith"]
