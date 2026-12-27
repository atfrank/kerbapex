"""What happens to a live recording afterwards: it is moved safely to another drive, and gets a title for YouTube. Nothing is uploaded here."""
import json
import os
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from stintradio import livecapture as LC, recordings as R
from stintradio.config import RecordingSettings

NAME = "RaceRoom Racing Experience_2026.12.27-12.02.mp4"


@pytest.fixture
def places(tmp_path, monkeypatch):
    src, to = tmp_path / "c", tmp_path / "d"
    src.mkdir()
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    return src, to, RecordingSettings(folder=str(src), move_to=str(to))


def make(folder, name=NAME, data=b"video" * 1000):
    (folder / name).write_bytes(data)
    return folder / name


def test_a_recording_is_moved_with_its_date(places):
    src, to, cfg = places
    f = make(src)
    os.utime(f, (1.7e9, 1.7e9))
    assert R.move_all(cfg, lambda: False) == 0
    assert (to / NAME).read_bytes() == b"video" * 1000 and not f.exists() and (to / NAME).stat().st_mtime == 1.7e9
    assert [p.name for p in to.iterdir()] == [NAME] and "Moved to" in R.read_move()


def test_only_the_recorders_own_files_are_touched(places):
    src, to, cfg = places
    make(src, "holiday.mp4"), make(src, "RaceRoom_notes.txt")
    assert R.move_all(cfg, lambda: False) == 0 and len(list(src.iterdir())) == 2 and not to.exists()


def test_a_bad_copy_keeps_the_original(places, monkeypatch):
    src, to, cfg = places
    f = make(src)
    monkeypatch.setattr(R, "digest", lambda path, wait: "something else")
    with pytest.raises(OSError):
        R.move(f, str(to))
    assert f.exists() and not list(to.iterdir())


def test_a_drive_that_drops_out_is_tried_again_and_then_left(places):
    src, to, cfg = places
    f, calls, naps = make(src), [], []

    def gone(path, folder, wait):
        calls.append(path)
        if len(calls) < 3:
            raise OSError("the device is not there")
        return R.move(path, folder, wait)
    assert R.move_all(cfg, lambda: False, sleep=naps.append, mover=gone) == 0 and len(naps) == 2 and not f.exists()
    f = make(src, NAME.replace("12.02", "13.02"))

    def never(*a):
        raise OSError("the device is not there")
    assert R.move_all(cfg, lambda: False, sleep=naps.append, mover=never) == 1 and f.exists() and "stays in" in R.read_move()


def test_it_holds_while_you_drive(places):
    src, to, cfg = places
    make(src)
    driving, naps = iter([True, True, True, False]), []
    assert R.move_all(cfg, lambda: next(driving, False), sleep=naps.append) == 0 and naps == [2.0] * 3


def test_a_full_drive_leaves_it_where_it_is(places):
    src, to, cfg = places
    f = make(src)
    assert R.move_all(cfg, lambda: False, mover=lambda p, d, w: R.move(p, d, w, free=lambda x: 10)) == 1
    assert f.exists() and "no room" in R.read_move()


def test_an_original_in_use_does_not_stop_the_others(places, monkeypatch):
    src, to, cfg = places
    a, b = make(src), make(src, NAME.replace("12.02", "13.02"))
    real = R.remove

    def remove(p):
        if p.name == a.name:
            raise R.InUse
        real(p)
    monkeypatch.setattr(R, "remove", remove)
    assert R.move_all(cfg, lambda: False) == 1 and a.exists() and not b.exists()
    monkeypatch.setattr(R, "remove", real)                                             # next time the copy is there already
    assert R.move_all(cfg, lambda: False) == 0 and not a.exists() and len(list(to.iterdir())) == 2


def test_two_recordings_with_one_name_are_both_kept(places):
    src, to, cfg = places
    to.mkdir()
    make(to, data=b"an older one")
    make(src)
    assert R.move_all(cfg, lambda: False) == 0 and (to / NAME).read_bytes() == b"an older one" and len(list(to.iterdir())) == 2
    assert len(R.recordings(str(to))) == 2                                             # the second name is still one of ours


def test_the_folder_itself_is_not_moved_into_itself(places):
    src, to, cfg = places
    assert R.move_all(cfg.model_copy(update={"move_to": str(src)}), lambda: False) == 0
    f = make(src)
    assert R.move_all(cfg.model_copy(update={"move_to": str(src) + os.sep}), lambda: False) == 0 and f.exists()
    assert R.newest(cfg) == f


def test_the_newest_recording_is_found_after_it_was_moved(places):
    src, to, cfg = places
    make(src)
    R.move_all(cfg, lambda: False)
    assert R.newest(cfg) == to / NAME
    blank = cfg.model_copy(update={"move_to": ""})
    assert R.newest(blank) == to / NAME                                                # the setting was emptied: still found
    R.say("Moving the recording…")
    assert R.last_file() == str(to / NAME)                                             # a later message does not forget it


def test_the_replay_of_the_recorded_race_is_found(tmp_path):
    t = datetime(2026, 12, 27, 12, 2).timestamp()
    rep = lambda name, at, session="Race": NS(name=name, timestamp=t + at, session=session)
    rs = [rep("before", -3000), rep("practice", 700, "Practice"), rep("this", 30), rep("after", 1500)]
    assert R.replay_of(tmp_path / NAME, 1088, rs).name == "this"
    assert R.replay_of(tmp_path / NAME, 1088, rs[:1]) is None and R.replay_of(tmp_path / "x.mp4", 1088, rs) is None


def test_the_text_says_it_was_recorded_live():
    from driverdirector import youtube
    from driverdirector.config import YouTubeSettings
    text = youtube.draft_metadata(YouTubeSettings(), "Alex Hartley", "Zolder", "Race", [], 900.0, "Finished P3.", music=False, voice=False,
                                  game="RaceRoom Racing Experience")["description"]
    assert "from the replay" in text                                                   # if this wording changes, live_text must follow
    live = R.live_text(text)
    assert "recorded live in RaceRoom" in live and "replay" not in live and "Finished P3." in live


@pytest.fixture
def director(tmp_path, monkeypatch):
    """DriverDirector's settings in a folder of the test's own, and a browser sign-in that only pretends."""
    from driverdirector import config, youtube
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(youtube, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(youtube, "channel_name", lambda cfg: "Alex's channel")
    asked = []
    monkeypatch.setattr(youtube, "authorize", lambda cfg, announce: asked.append(cfg.client_secret_path) or announce("url") or {"channel": "Alex's channel"})
    return tmp_path, config, asked


def test_connecting_keeps_a_good_client_file_only(director):
    folder, config, asked = director
    bad, good, lines = folder / "bad.json", folder / "good.json", []
    bad.write_text("{}")
    good.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
    assert R.youtube_state()["client"] is False
    assert R.connect(str(bad), lines.append) == 1 and not asked and "Not connected" in lines[-1]
    assert config.Settings.load().youtube.client_secret_path == ""
    assert R.connect(str(good), lines.append) == 0 and asked == [str(good)] and "Alex's channel" in lines[-1]
    assert R.connect("", lines.append) == 0 and asked == [str(good)] * 2                 # signing in again needs no file
    st = R.youtube_state()
    assert st["client"] is True and st["channel"] == ""                                 # a client file, but no sign-in kept yet


def test_the_button_names_the_channel():
    from stintradio.livecapture_tab import youtube_button
    assert youtube_button(None) == youtube_button({"channel": ""}) == "Connect YouTube"
    assert youtube_button({"channel": "Alex's channel"}) == "YouTube: Alex's channel"


def test_a_finished_recording_starts_the_mover():
    seen = []
    r = LC.Recorder(RecordingSettings(), finished=lambda: seen.append(1))
    r.last = {"why": "the race is over"}
    r._after()
    assert seen == [1]


def test_an_old_message_of_a_mover_that_was_ended_is_not_shown():
    R.say("Moving…")
    at = json.loads(R.move_file().read_text(encoding="utf-8"))["at"]
    assert R.read_move(at + 5) == "Moving…" and R.read_move(at + 60) == ""
