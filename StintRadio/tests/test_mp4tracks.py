"""Hiding the separate sound tracks from video players: on small made-up files."""
import os
import struct

import pytest

from stintradio import livecapture as LC, mp4tracks as M, recordings as R


def box(kind, data=b""):
    return struct.pack(">I4s", len(data) + 8, kind) + data


def trak(handler):
    return box(b"trak", box(b"tkhd", bytes(84)) + box(b"mdia", box(b"hdlr", bytes(8) + handler + bytes(12))))


def film(path, extra=b"", sounds=4):
    path.write_bytes(box(b"ftyp", b"isom") + struct.pack(">I4sQ", 1, b"mdat", 16 + 50) + b"m" * 50
                     + box(b"moov", box(b"mvhd", bytes(100)) + box(b"free", bytes(30)) + trak(b"vide") + trak(b"soun") * sounds + extra))
    os.utime(path, (1.7e9, 1.7e9))
    return str(path)


def test_only_the_full_mix_stays_visible_and_it_can_be_undone(tmp_path):
    f = film(tmp_path / "a.mp4")
    before = (tmp_path / "a.mp4").read_bytes()
    assert M.visible(f) == 4 and M.show(f, every=False) == 3 and M.visible(f) == 1
    after = (tmp_path / "a.mp4").read_bytes()
    assert len(after) == len(before) and os.stat(f).st_mtime == 1.7e9
    assert after.index(b"soun") < after.rindex(b"trak") + 200 and after.count(b"trak") == 2        # the picture and the first sound
    assert M.show(f, every=False) == 0 and M.show(f, every=True) == 3
    assert (tmp_path / "a.mp4").read_bytes() == before


def test_a_recording_that_was_cut_short_is_left_alone(tmp_path):
    f = film(tmp_path / "a.mp4", extra=box(b"mvex"))
    before = (tmp_path / "a.mp4").read_bytes()
    assert M.show(f, every=False) == 0 and (tmp_path / "a.mp4").read_bytes() == before


def test_a_broken_file_is_not_written_to(tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(box(b"ftyp", b"isom") + struct.pack(">I4s", 5000, b"moov") + b"x" * 40)
    before = f.read_bytes()
    with pytest.raises(ValueError):
        M.show(str(f), every=False)
    assert f.read_bytes() == before


def test_the_command(tmp_path):
    f, said = film(tmp_path / "a.mp4"), []
    assert R.main(["tracks", "hide", f], None, said.append) == 0 and M.visible(f) == 1
    assert R.main(["tracks", "show", f], None, said.append) == 0 and M.visible(f) == 4 and said[-1].endswith("4")
    assert R.main(["tracks", f], None, said.append) == 2 and R.main(["tracks", "hide", f + "x"], None, said.append) == 1


def test_obs_has_finished_the_file_before_it_is_touched(monkeypatch):
    from types import SimpleNamespace as NS
    busy = [True, True, False]
    monkeypatch.setattr(LC.time, "sleep", lambda s: None)
    obs = LC.Obs()
    obs.c = NS(stop_record=lambda: NS(output_path="a.mp4"), get_record_status=lambda: NS(output_active=busy.pop(0)))
    assert obs.stop() == "a.mp4" and not busy
