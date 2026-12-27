"""The checks that keep a RaceRoom video run from failing late: disk space, raw files, a recording that died, joined videos."""
import os
import types

import pytest

from driverdirector import raceroom as rr
from driverdirector.config import RaceRoomSettings


def _video(folder, name, age, size=10):
    p = folder / name
    p.write_bytes(b"x" * size)
    os.utime(p, (1_700_000_000 - age, 1_700_000_000 - age))
    return p


def test_space_needed_grows_with_length_and_passes():
    one, two = rr.space_needed(17 * 60, 1), rr.space_needed(17 * 60, 2)
    assert 30 * rr.GB < one < two < 60 * rr.GB
    assert rr.space_needed(61 * 60, 2) > 150 * rr.GB          # an hour-long race, played twice


def test_raw_recordings_are_told_from_finished_videos(tmp_path):
    raw = _video(tmp_path, "LusailInternationalCircuit-20261007-R1 (7).mp4", 5)
    done = _video(tmp_path, "Daytona-International-Speedway_2026-11-14_Race_Alex-Hartley.mp4", 9)
    joined = _video(tmp_path, "RaceRoom_2026-11-14_2-races_Alex-Hartley.mp4", 1)
    assert rr.is_raw(raw) and not rr.is_raw(done) and not rr.is_raw(joined)
    assert rr.finished_videos(str(tmp_path)) == [done, joined]         # oldest first, raw files left out


def test_full_drive_is_refused_before_anything_starts(tmp_path):
    with pytest.raises(rr.SpaceError) as e:
        rr.check_space(str(tmp_path), 17 * 60, 2, free=lambda d: 38 * 2 ** 20)
    assert "too full" in str(e.value) and "0 GB free" in str(e.value)
    assert rr.check_space(str(tmp_path), 17 * 60, 2, free=lambda d: 900 * rr.GB) == 900 * rr.GB


def test_make_room_deletes_oldest_finished_videos_only(tmp_path):
    raw = _video(tmp_path, "LusailInternationalCircuit-20261007-R1.mp4", 99)
    old = _video(tmp_path, "Spa_2026-10-01_Race_Alex-Hartley.mp4", 50)
    kept = _video(tmp_path, "Spa_2026-10-02_Race_Alex-Hartley.mp4", 40)
    new = _video(tmp_path, "Spa_2026-11-14_Race_Alex-Hartley.mp4", 1)
    free = lambda d: (100 if old.exists() else 300) * rr.GB
    said = []
    rr.check_space(str(tmp_path), 60 * 60, 2, make_room=True, keep=(str(kept),), free=free, say=said.append)
    assert not old.exists() and kept.exists() and new.exists() and raw.exists()
    assert said and "Spa_2026-10-01" in said[0]
    with pytest.raises(rr.SpaceError):                         # without the option nothing is deleted
        rr.check_space(str(tmp_path), 600 * 60, 2, free=lambda d: 100 * rr.GB)
    assert kept.exists() and new.exists()


def test_remove_raw_deletes_only_what_exists(tmp_path):
    a = _video(tmp_path, "raw1.mp4", 1)
    rec = rr.Recording(str(a), 0.0, 10.0, [])
    assert rr.remove_raw(rec, None, rr.Recording("", 0.0, 10.0, [])) == [str(a)]
    assert not a.exists()


def test_join_chapters_and_draft():
    ch = rr.join_chapters([("Interlagos", 1025.0, 15), ("Daytona", 3684.0, 6)])
    assert ch[0] == (0.0, "Interlagos: race start (finished P15)")
    assert ch[3] == (1025.0, "Daytona: race start (finished P6)")
    assert [t for t, _ in ch] == sorted(t for t, _ in ch) and len(ch) == 6
    drafts = [{"title": "Alex Hartley | Interlagos Race | RaceRoom Racing Experience", "tags": ["simracing"],
               "description": "First race.\n\nMade with DriverDirector."},
              {"title": "Alex Hartley | Daytona Race | RaceRoom Racing Experience", "tags": [],
               "description": "Second race.\n\nMade with DriverDirector."}]
    d = rr.join_draft(drafts, [1025.0, 3684.0], [15, 6])
    assert d["title"] == "Alex Hartley | Interlagos + Daytona | RaceRoom Racing Experience"
    lines = d["description"].splitlines()
    assert lines[:2] == ["First race.", "Second race."] and "Chapters" in lines
    assert "0:00 Interlagos: race start (finished P15)" in lines and "17:05 Daytona: race start (finished P6)" in lines
    assert lines[-1] == "Made with DriverDirector." and d["tags"] == ["simracing"]


def test_join_videos_lists_the_parts_and_cleans_up(tmp_path):
    seen = {}

    def run(cmd):
        seen["cmd"] = cmd
        seen["list"] = open(cmd[cmd.index("-i") + 1], encoding="utf-8").read()
        return types.SimpleNamespace(returncode=0)
    out = str(tmp_path / "joined.mp4")
    assert rr.join_videos([r"D:\Videos\a (2).mp4", r"D:\Videos\b.mp4"], out, run=run) == out
    assert seen["list"] == "file 'D:/Videos/a (2).mp4'\nfile 'D:/Videos/b.mp4'\n"
    assert seen["cmd"][-3:] == ["-c", "copy", out] and not (tmp_path / "joined.txt").exists()
    with pytest.raises(RuntimeError):
        rr.join_videos(["a.mp4"], out, run=lambda cmd: types.SimpleNamespace(returncode=1))


class _Game:
    def need_front(self): pass
    def camera(self, cue): pass
    def start_playing(self): pass
    def press(self, key, **kw): pass


class _Obs:
    """An OBS whose recording dies after `alive` status checks."""

    def __init__(self, alive):
        self.alive, self.stopped = alive, False

    def set_scene(self, name): pass
    def start_record(self, directory=None): pass

    def status(self):
        self.alive -= 1
        return {"connected": True, "recording": self.alive >= 0}

    def stop_record(self):
        self.stopped = True
        return "raw.mp4" if self.alive >= 0 else ""


def _fast_clock(monkeypatch):
    now = [0.0]

    def tick():
        now[0] += 0.5
        return now[0]
    monkeypatch.setattr(rr.time, "monotonic", tick)
    monkeypatch.setattr(rr.time, "sleep", lambda s: None)


def test_recording_stops_when_obs_stops_recording(monkeypatch, tmp_path):
    _fast_clock(monkeypatch)
    info = rr.ReplayInfo.__new__(rr.ReplayInfo)
    info.name, info.duration = "x", 600.0
    cfg = RaceRoomSettings()
    obs = _Obs(alive=1)
    with pytest.raises(rr.RecordingLost):
        rr.record(info, _Game(), obs, cfg, load=False)
    assert obs.stopped                                          # and it does not play the other nine minutes


def test_recording_runs_through_while_obs_records(monkeypatch):
    _fast_clock(monkeypatch)
    info = rr.ReplayInfo.__new__(rr.ReplayInfo)
    info.name, info.duration = "x", 60.0
    rec = rr.record(info, _Game(), _Obs(alive=10_000), RaceRoomSettings(), load=False)
    assert rec.raw == "raw.mp4" and rec.duration == 60.0
