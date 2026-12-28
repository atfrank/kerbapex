"""Recording while you drive: what is worked out beforehand, the files the hidden OBS starts with, the scene, and when a recording starts,
ends and warns. No OBS, game, camera or microphone is opened here."""
import json
from types import SimpleNamespace as NS

import pytest

from stintradio import livecapture as LC, livecapture_setup as RS, livecapture_tab as TAB, housekeeping
from stintradio.config import RecordingSettings, Settings

WIN = {"outer": (0, 0, 1936, 1119), "client": (8, 31, 1928, 1111), "title": "RaceRoom Racing Experience", "class": "One", "exe": "RRRE64.exe"}
GEOM = {"anchor": "top-right", "w": 480, "h": 448, "dx": 60, "dy": 272}


class Client:
    """Just enough of OBS's websocket."""

    def __init__(self, devices=()):
        self.inputs, self.tracks, self.places, self.video, self.devs = {}, {}, {}, None, list(devices)
        self.filters = {}

    def get_input_list(self):
        return NS(inputs=[{"inputName": n} for n in self.inputs])

    def create_input(self, scene, name, kind, settings, enabled):
        self.inputs[name] = {"kind": kind, **settings}

    def set_input_settings(self, name, settings, overlay):
        self.inputs[name].update(settings)

    def remove_input(self, name):
        del self.inputs[name]

    def get_scene_item_id(self, scene, name):
        return NS(scene_item_id=name)

    def set_scene_item_transform(self, scene, item, t):
        self.places[item] = t

    def set_video_settings(self, *a):
        self.video = a

    def set_input_audio_tracks(self, name, on):
        self.tracks[name] = {int(k) for k, v in on.items() if v}

    def get_source_filter_list(self, name):
        return NS(filters=[{"filterName": f} for s, f in self.filters if s == name])

    def create_source_filter(self, source, name, kind, settings):
        assert (source, name) not in self.filters
        self.filters[source, name] = {"kind": kind, **settings}

    def remove_source_filter(self, source, name):
        del self.filters[source, name]

    def set_source_filter_settings(self, source, name, settings, overlay):
        self.filters[source, name].update(settings)

    def get_input_properties_list_property_items(self, name, prop):
        return NS(property_items=self.devs)


def build(cfg, engineer=True, geom=GEOM, client=None):
    obs = LC.Obs()
    obs.c = client or Client()
    return obs.c, obs.build(cfg, WIN, "http://127.0.0.1:6420", geom, engineer)


# ---- worked out beforehand -------------------------------------------------------------------------------------------

def test_bitrate_and_room_follow_the_picture():
    assert RS.auto_bitrate(1920, 1080, 60) == 120 and RS.auto_bitrate(3840, 2160, 60) == 200
    assert RS.bitrate(RecordingSettings(bitrate_mbps=80), 1920, 1080) == 80
    assert 93 < LC.gb_needed(RecordingSettings(), 3840, 2160) < 95                     # 60 minutes and the 10 GB that stay free


def test_the_picture_is_enlarged_and_never_made_smaller():
    assert RS.picture(RecordingSettings(), 1920, 1080) == (3840, 2160)
    assert RS.picture(RecordingSettings(), 1896, 1024) == (3840, 2072)                # the shape of the window is kept, no bars
    assert RS.picture(RecordingSettings(), 3440, 1440) == (3840, 1604)
    assert RS.picture(RecordingSettings(), 5120, 1440) == (5120, 1440)
    assert RS.picture(RecordingSettings(size="1440p"), 1920, 1080) == (2560, 1440)
    assert RS.picture(RecordingSettings(size="game"), 1898, 1026) == (1896, 1024)


def test_the_slower_preset_is_only_used_where_the_card_keeps_up():
    assert RS.encoder_settings(RecordingSettings(), 1920, 1080)["preset"] == "quality"
    assert RS.encoder_settings(RecordingSettings(), 3840, 2160)["preset"] == "balanced"


def test_a_full_drive_lowers_the_quality_before_it_stops_the_recording():
    cfg = RecordingSettings()
    assert LC.fitted(cfg, 3840, 2160, 300) == 200 and LC.fitted(cfg, 3840, 2160, 60) == 110
    assert LC.gb_needed(cfg.model_copy(update={"bitrate_mbps": 110}), 3840, 2160) <= 60
    assert LC.fitted(cfg, 3840, 2160, 5) == LC.LEAST_MBPS
    assert LC.fitted(RecordingSettings(bitrate_mbps=300), 3840, 2160, 60) == 300      # your own number is never changed


def test_the_overlay_sits_where_it_does_on_the_screen():
    """On screen it is placed by the window with its frame; the picture starts inside the frame."""
    x, y, w, h = LC.overlay_place(GEOM, WIN["outer"], WIN["client"])
    assert (x + 8, y + 31, w, h) == (1936 - 480 - 60, 272, 480, 448)
    assert LC.overlay_place(None, WIN["outer"], WIN["client"]) is None


def test_the_camera_box_stays_inside_the_picture():
    for corner in ("top-left", "top-right", "bottom-left", "bottom-right"):
        t = LC.camera_box(RecordingSettings(camera_corner=corner, camera_size=0.25), 1920, 1080)
        assert t["boundsWidth"] == 480 and t["boundsHeight"] == 270
        assert t["positionX"] == (24 if "left" in corner else 1920 - 480 - 24)
        assert t["positionY"] == (24 if "top" in corner else 1080 - 270 - 24)


def test_window_names_are_escaped_for_obs():
    assert LC.obs_window("Game: the #1", "One", "a.exe") == "Game#3A the #221:One:a.exe"


def test_a_device_is_found_by_a_part_of_its_name():
    items = [{"itemName": "", "itemValue": ""}, {"itemName": "Desk Mic", "itemValue": "a"}, {"itemName": "Headset (Wireless)", "itemValue": "b"}]
    assert LC.pick(items, "headset")["itemValue"] == "b" and LC.pick(items, "")["itemValue"] == "a"
    assert LC.pick(items, "none like it") is None and LC.pick([], "") is None


# ---- the hidden OBS's own files --------------------------------------------------------------------------------------

def test_the_start_files_have_no_microphone_and_a_new_password(tmp_path):
    one = RS.write_config(RecordingSettings(), 1920, 1080, r"D:\Clips", tmp_path)
    two = RS.write_config(RecordingSettings(), 1920, 1080, r"D:\Clips", tmp_path)
    base = tmp_path / "config" / "obs-studio"
    scenes = json.loads((base / "basic" / "scenes" / "KerbApex.json").read_text(encoding="utf-8"))
    assert [s["id"] for s in scenes["sources"]] == ["scene"] and not any("Audio" in k for k in scenes)
    ws = json.loads((base / "plugin_config" / "obs-websocket" / "config.json").read_text(encoding="utf-8"))
    assert ws["auth_required"] is True and ws["server_password"] == two != one and ws["server_port"] != 4455
    assert RS.saved_password(tmp_path) == two
    ini = (base / "basic" / "profiles" / "KerbApex" / "basic.ini").read_text(encoding="utf-8")
    assert "RecFormat2=hybrid_mp4" in ini and "RecTracks=15" in ini and "RecEncoder=h265_texture_amf" in ini and "RecFilePath=D:/Clips" in ini
    user = (base / "user.ini").read_text(encoding="utf-8")
    assert "ProcessPriority=BelowNormal" in user and "ConfirmOnExit=false" in user


def test_only_hardware_encoders_can_be_chosen():
    assert all("amf" in e for e in RS.ENCODERS.values())
    with pytest.raises(ValueError):
        RecordingSettings(encoder="x264")


def test_the_copy_has_its_own_name_and_is_renewed_after_an_update(tmp_path):
    src, dst = tmp_path / "obs-studio", tmp_path / "copy"
    for f in ("bin/64bit/obs64.exe", "core/a/a.dll", "data/x.txt", "obs-plugins/64bit/logi_obs_plugin_x64.dll", "obs-plugins/64bit/keep.dll"):
        (src / f).parent.mkdir(parents=True, exist_ok=True)
        (src / f).write_text("one")
    assert not RS.is_ready(dst)
    RS.copy_obs(src, dst)
    assert RS.is_current(src, dst) and RS.exe_path(dst).is_file() and not (dst / "bin/64bit/obs64.exe").exists()
    assert not (dst / "obs-plugins/64bit/logi_obs_plugin_x64.dll").exists() and (dst / "obs-plugins/64bit/keep.dll").exists()
    assert (src / "bin/64bit/obs64.exe").read_text() == "one"                         # the installed one is as it was
    (dst / "config").mkdir()
    (src / "bin/64bit/obs64.exe").write_text("newer")
    assert RS.is_ready(dst) and not RS.is_current(src, dst)
    RS.copy_obs(src, dst)
    assert RS.is_current(src, dst) and (dst / "config").is_dir()


def test_it_starts_hidden_and_apart_from_your_own_obs():
    cmd = RS.start_command()
    assert {"--portable", "--multi", "--minimize-to-tray"} <= set(cmd) and "obs64.exe" not in cmd[0]


# ---- the scene -------------------------------------------------------------------------------------------------------

def test_nothing_is_opened_that_was_not_asked_for():
    c, notes = build(RecordingSettings())
    assert set(c.inputs) == {"Game", "Overlay", "Game sound", "Engineer"} and not notes
    assert c.video == (60, 1, 3840, 2160, 3840, 2160)
    assert c.inputs["Game"]["kind"] == "game_capture" and c.inputs["Game"]["window"].endswith(":RRRE64.exe")
    assert c.inputs["Overlay"]["url"].endswith("/overlay_native")


def test_everything_in_the_picture_grows_with_it():
    small, _ = build(RecordingSettings(size="game", camera=False))
    big, _ = build(RecordingSettings())
    assert small.video[1:4] == (1, 1920, 1080) and ("Game", "Enlarge") not in small.filters
    assert big.filters["Game", "Enlarge"] == {"kind": "scale_filter", "resolution": "3840x2160", "sampling": "lanczos"}
    a, b = small.places["Overlay"], big.places["Overlay"]
    assert (b["positionX"], b["positionY"]) == (2 * a["positionX"], 2 * a["positionY"])
    for side, scale in (("width", "scaleX"), ("height", "scaleY")):
        assert abs(big.inputs["Overlay"][side] * b[scale] - 2 * small.inputs["Overlay"][side]) < 2
        assert abs(b["scaleX"] - b["scaleY"]) < 1e-9
    assert LC.camera_box(RecordingSettings(camera_corner="top-left"), 3840, 2160, 2.0)["positionX"] == 48
    build(RecordingSettings(size="game"), client=big)
    assert ("Game", "Enlarge") not in big.filters


def test_every_sound_has_its_own_track_and_all_are_on_the_first():
    c, _ = build(RecordingSettings(mic=True))
    assert c.tracks == {"Game sound": {1, 2}, "Microphone": {1, 3}, "Engineer": {1, 4}}


def test_without_the_engineers_window_the_first_track_is_all_the_pcs_sound():
    c, notes = build(RecordingSettings(), engineer=False)
    assert c.tracks == {"Game sound": {2}, "PC sound": {1}} and "Engineer" not in c.inputs and notes


def test_your_voice_is_made_louder_and_its_peaks_are_held():
    c, notes = build(RecordingSettings(mic=True))
    assert c.filters["Microphone", "Louder"] == {"kind": "gain_filter", "db": 12.0}
    assert [f for s, f in c.filters if s == "Microphone"] == ["Louder", "Peaks"] and not notes
    build(RecordingSettings(mic=True, mic_boost_db=6), client=c)
    assert c.filters["Microphone", "Louder"]["db"] == 6.0 and len(c.filters) == 3
    assert not [s for s, f in build(RecordingSettings())[0].filters if s == "Microphone"]


def test_a_voice_that_cannot_be_made_louder_does_not_cost_the_recording(monkeypatch):
    monkeypatch.delattr(Client, "create_source_filter")
    c, notes = build(RecordingSettings(mic=True))
    assert "Microphone" in c.tracks and notes == ["your microphone could not be made louder"]


def test_the_microphone_is_the_one_you_talk_to_the_engineer_with():
    s = Settings()
    s.live.ptt_mic = "Microphone (Headset A)"
    assert LC.for_recording(s).mic_device == "Microphone (Headset A)" and s.recording.mic_device == ""
    s.recording.mic_device = "C920"
    assert LC.for_recording(s).mic_device == "C920"


def test_a_missing_camera_does_not_cost_the_recording():
    c, notes = build(RecordingSettings(camera=True, camera_device="C920"))
    assert "Camera" not in c.inputs and any("camera" in n for n in notes)
    c, notes = build(RecordingSettings(camera=True, camera_device="c920"), client=Client([{"itemName": "Webcam C920", "itemValue": "cam-id"}]))
    assert c.inputs["Camera"]["video_device_id"] == "cam-id" and c.places["Camera"]["boundsWidth"] > 300 and not notes


def test_what_is_switched_off_is_let_go():
    c, _ = build(RecordingSettings(mic=True))
    build(RecordingSettings(overlay=False), client=c)
    assert "Microphone" not in c.inputs and "Overlay" not in c.inputs


# ---- when it starts and ends -----------------------------------------------------------------------------------------

def test_a_race_ends_in_the_main_menu_not_at_the_flag_or_a_pause():
    r = LC.RaceWatch("race")
    assert not r.start({"driving": True, "type": 0}) and not r.start({"driving": False, "type": 2}) and r.start({"driving": True, "type": 2})
    assert not r.over({"driving": False, "type": 2}, 100.0)                           # paused, or the results
    assert not r.over({"type": None}, 101.0) and not r.over({"type": None}, 105.0) and r.over({"type": None}, 107.0)
    r.over({"type": None}, 200.0)
    assert not r.over({"type": 2}, 203.0) and not r.over({"type": None}, 207.0)       # a moment without a reading is not the end
    assert LC.RaceWatch("session").start({"driving": True, "type": 0}) and not LC.RaceWatch("session").start({"driving": True, "type": None})


def test_lost_frames_warn_only_when_they_matter():
    k = LC.Lost()
    assert not k.add(0, 1000, 5, 1000, 0)["warn"]                                     # what was lost before the start does not count
    assert not k.add(30, 2800, 6, 2800, 1)["warn"]
    st = k.add(60, 4600, 80, 4600, 1)
    assert st["warn"] and st["lost"] == 76 and st["frames"] == 3600


class FakeObs:
    def __init__(self, size_ok=True, die_at=None):
        self.up, self.log, self.t, self.die_at, self.picture = False, [], 0, die_at, True

    def alive(self): return self.up
    def has_picture(self): return self.picture
    def launch(self, cfg, *a): self.up, self.rate = True, cfg.bitrate_mbps; self.log.append("launch")
    def build(self, *a): self.log.append("build"); return []
    def start(self, name, where): self.log.append("start " + name)
    def stop(self): self.log.append("stop"); return "D:/Clips/a.mp4"
    def close(self): self.up and self.log.append("close"); self.up = False

    def progress(self):
        self.t += 1
        if self.t == self.die_at:
            self.up = False
            raise OSError("gone")
        return {"active": True, "seconds": self.t, "bytes": self.t * 10 ** 6, "counts": (self.t * 60, 0, self.t * 60, 0)}


class FakeGame:
    """Plays a list of moments, one per look; the last one stays."""

    def __init__(self, *moments):
        self.moments, self.n = list(moments), 0

    def look(self):
        m = self.moments[min(self.n, len(self.moments) - 1)]
        self.n += 1
        return {"exe": "RRRE64.exe", "driving": False, "type": None, **m}

    def window(self): return WIN


def recorder(monkeypatch, tmp_path, game, obs=None, cfg=None, free=500, on_sleep=lambda n: None):
    monkeypatch.setattr(RS, "is_ready", lambda root=None: True)
    monkeypatch.setattr(LC, "amd_also_records", lambda: "")
    clock = {"t": 0.0, "n": 0}

    def sleep(s):
        clock["t"] += s
        clock["n"] += 1
        on_sleep(clock["n"])
        assert clock["n"] < 500, "it never ended"
    cfg = cfg or RecordingSettings(folder=str(tmp_path / "clips"), auto="race")
    room = free if callable(free) else (lambda d: free * LC.GB)
    return LC.Recorder(cfg, obs=obs or FakeObs(), game=game, now=lambda: clock["t"], sleep=sleep, free=room,
                       fetch=lambda url: None if "6421" in url else {"geom": GEOM}, engineer=lambda: True)


MENU, RACE, PAUSE = {}, {"driving": True, "type": 2}, {"type": 2}


def test_watching_gets_ready_in_the_menu_and_records_the_race(monkeypatch, tmp_path):
    seen = []
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, MENU, MENU, RACE, *[RACE] * 5, PAUSE, *[MENU] * 60), on_sleep=lambda n: seen.append(LC.read_status()["state"]) or (
        n == 40 and LC.request_stop()))
    assert r.watch() == 0
    assert r.obs.log == ["launch", "build", "start RaceRoom Racing Experience", "stop", "close"]
    assert r.last["file"] == "D:/Clips/a.mp4" and r.last["why"] == "the race is over"
    assert "recording" in seen and LC.read_status()["state"] == "off"


def test_obs_is_never_started_in_the_middle_of_a_race(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(RACE), on_sleep=lambda n: n == 10 and LC.request_stop())
    r.watch()
    assert r.obs.log == []


def test_stop_ends_this_race_only_and_it_is_not_started_again(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, MENU, RACE), on_sleep=lambda n: n in (5, 30) and LC.request_stop())
    r.watch()
    assert r.obs.log.count("start RaceRoom Racing Experience") == 1 and r.last["why"] == "stopped"


def test_less_room_after_a_race_starts_obs_anew_with_a_quality_that_fits(monkeypatch, tmp_path):
    room = {"gb": 500}
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU), free=lambda d: room["gb"] * LC.GB,
                 on_sleep=lambda n: room.update(gb=60) if n == 5 else n == 12 and LC.request_stop())
    r.watch()
    assert r.obs.log == ["launch", "build", "close", "launch", "build", "close"] and r.obs.rate == 110
    assert any("lowered to 110" in n for n in r.notes)


def test_another_window_size_does_not_restart_obs(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU))
    r.ready()
    monkeypatch.setattr(r.game, "window", lambda: {**WIN, "client": (0, 0, 1896, 1024)})
    r.ready()
    assert r.obs.log == ["launch", "build", "build"]


@pytest.mark.parametrize("free, why", [(3, "Not enough room"), (None, "nearly full")])
def test_a_full_drive_is_seen_before_and_during(monkeypatch, tmp_path, free, why):
    left = iter([500, 500, 500, 5, 5, 5])
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, RACE), free=free or (lambda d: next(left) * LC.GB))
    code = r.once()
    assert why in LC.read_status()["message"] and code == (1 if free else 0)
    assert ("stop" in r.obs.log) == (free is None)


def test_when_obs_dies_it_says_so_and_ends_without_an_error_of_its_own(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, RACE), obs=FakeObs(die_at=4))
    assert r.once() == 1
    st = LC.read_status()
    assert st["state"] == "error" and "kept" in st["message"]


def test_a_drive_that_drops_out_does_not_cost_the_recording(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, RACE, RACE, {"exe": ""}))
    r.writable = lambda where: where != r.where
    began = []
    r.obs.start = lambda name, where: began.append(where)
    assert r.once() == 0 and began == [LC.folder(RecordingSettings())] and any("did not answer" in n for n in r.notes)
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, RACE))
    r.writable = lambda where: False
    assert r.once() == 1 and "cannot be written" in LC.read_status()["message"]


def test_a_recording_that_breaks_off_goes_on_in_a_second_file(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, *[RACE] * 8, {"exe": ""}))
    good, n, began = r.obs.progress, [0], []
    r.obs.start = lambda name, where: began.append(where)
    r.writable = lambda where: True

    def progress():
        n[0] += 1
        return {**good(), "active": n[0] != 3}
    r.obs.progress = progress
    assert r.once() == 0 and len(began) == 2 and r.last["why"] == "the game was closed" and any("second file" in x for x in r.notes)


def test_a_folder_is_tried_before_obs_gets_it(tmp_path):
    assert LC.writable(str(tmp_path / "new")) and not list((tmp_path / "new").iterdir())
    (tmp_path / "file").write_text("x")
    assert not LC.writable(str(tmp_path / "file" / "sub"))


def test_the_game_closing_ends_the_recording(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, RACE, RACE, {"exe": ""}))
    assert r.once() == 0 and r.last["why"] == "the game was closed"


def test_it_waits_for_the_games_picture_but_not_for_ever(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU, RACE, RACE, {"exe": ""}))
    r.obs.picture = False
    assert r.once() == 0 and "start RaceRoom Racing Experience" in r.obs.log and any("picture" in n for n in r.notes)


def test_not_while_a_replay_video_is_made(monkeypatch, tmp_path):
    r = recorder(monkeypatch, tmp_path, FakeGame(MENU))
    r.fetch = lambda url: {}
    assert r.once() == 1 and "replay video" in LC.read_status()["message"] and r.obs.log == []


def test_setting_up_is_refused_while_driving():
    with pytest.raises(LC.Problem, match="driving"):
        LC.setup(RecordingSettings(), print, FakeGame(RACE))


# ---- the panel and the rest of StintRadio ----------------------------------------------------------------------------

def test_a_recorder_that_was_ended_does_not_look_busy():
    LC.RS.home().mkdir(parents=True, exist_ok=True)
    LC.status_file().write_text(json.dumps({"state": "recording", "at": 1000.0}), encoding="utf-8")
    assert LC.read_status(now=1010.0)["state"] == "recording" and LC.read_status(now=1200.0)["state"] == "off"


def test_the_status_line():
    st = {"state": "recording", "seconds": 754, "bytes": 3 * LC.GB, "free_gb": 100, "lost": {"lost": 2, "frames": 45000, "warn": False}}
    text, colour = TAB.status_line(st, True)
    assert "12:34" in text and "3.0 GB" in text and "2 of 45000" in text and colour == TAB.BAD
    text, colour = TAB.status_line({**st, "lost": {"warn": True}, "message": "Frames are being lost"}, True)
    assert "Frames are being lost" in text and colour == TAB.WARN
    assert "Set up recording" in TAB.status_line({"state": "off"}, False)[0]


def test_settings_are_checked_and_the_others_kept():
    s = {"live": {"game": "lmu"}, "recording": {"folder": "D:/Clips"}}
    new = TAB.changed(s, {"camera_size": 0.3})
    assert new["live"] == {"game": "lmu"} and new["recording"]["folder"] == "D:/Clips" and new["recording"]["camera_size"] == 0.3
    with pytest.raises(ValueError):
        TAB.changed(s, {"camera_size": 5})


def test_the_server_keeps_the_recording_settings():
    from fastapi.testclient import TestClient
    from stintradio.server import create_app
    c = TestClient(create_app(Settings()))
    body = c.get("/api/settings").json()
    body["recording"]["auto"] = "race"
    assert c.put("/api/settings", json=body).json()["recording"]["auto"] == "race" and Settings.load().recording.auto == "race"


def test_the_recorder_is_not_taken_for_a_stray_server():
    assert housekeeping.kind("pythonw.exe -m stintradio record watch") == "other"


def test_the_voice_window_is_one_obs_accepts():
    from stintradio import voicewindow
    assert not voicewindow.ex_style() & 0x00000080                                     # a tool window would be skipped
    assert voicewindow.ex_style() & 0x08000000                                         # and it never takes the focus
