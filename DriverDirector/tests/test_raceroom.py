import struct

from driverdirector import raceroom as rr
from driverdirector.config import RaceRoomSettings


def _vcr(tmp_path, **kv):
    body = b"IRSR" + b"\x00" * 8
    for k, v in {"car_class": "DTM 2026", "duration": "447.257", "finish_position": "3", "session": "Race",
                 "timestamp": "1793051160", "track_name": "Zandvoort", "track_layout": "Grand Prix",
                 "car_model": "BMW M4", **kv}.items():
        body += struct.pack("<I", len(k)) + k.encode() + struct.pack("<I", len(v)) + v.encode()
    p = tmp_path / "2026-10-26 Zandvoort Grand Prix_1.Vcr"
    p.write_bytes(body.replace(b"IRSR\x00\x00\x00\x00\x00\x00\x00\x00", b"IRSR\x00\x00\x00\x00\x00\x00\x00\x00" + struct.pack("<I", 9), 1))
    return p


def test_header_and_library(tmp_path):
    p = _vcr(tmp_path)
    r = rr.replay_info(p)
    assert (r.track, r.session, r.finish, r.duration) == ("Zandvoort", "Race", 3, 447.257)
    assert rr.find_replay("Zandvoort Grand Prix_1", [r]) is r
    assert rr.list_replays(tmp_path)[0].name == p.stem


def test_camera_plan_alternates_and_covers_duration():
    cfg = RaceRoomSettings()
    plan = rr.camera_plan(300, cfg)
    assert plan[0].group == "external" and plan[0].t == 0
    assert all(a.group != b.group for a, b in zip(plan, plan[1:]))
    assert plan[-1].t < 300 - cfg.min_shot + 0.01
    assert all(b.t - a.t >= cfg.min_shot for a, b in zip(plan, plan[1:]))
    assert rr.camera_plan(300, cfg) == plan          # same seed, same plan


def test_camera_plan_steps_through_the_variants_of_each_group():
    plan = rr.camera_plan(1200, RaceRoomSettings())
    assert all(rr.CAMERA_FIRST.get(c.group, 1) <= c.presses <= rr.CAMERA_VARIANTS[c.group] for c in plan)
    assert {c.presses for c in plan if c.group == "onboard"} - {3}      # onboard reaches beyond its first usable camera
    assert all(c.presses == 1 for c in plan if c.group in ("external", "chase"))


def test_camera_angles_do_not_repeat_until_the_group_has_used_them_all():
    plan = rr.camera_plan(3600, RaceRoomSettings(), seed=3)
    assert not any(c.group in ("driving", "chase") for c in plan)     # the user does not want chase views
    for g in ("onboard", "cycle"):
        angles = [c.presses for c in plan if c.group == g]
        n = len(range(rr.CAMERA_FIRST.get(g, 1), rr.CAMERA_VARIANTS[g] + 1))
        assert len(angles) > n, g                                   # an hour of video goes round every group at least once
        for i in range(0, len(angles) - n + 1, n):
            assert len(set(angles[i:i + n])) == n, (g, angles)      # each round uses every angle once
        assert all(a != b for a, b in zip(angles, angles[1:])), (g, angles)
    singles = [c.t for c in plan if c.group in ("external", "chase")]
    assert len(singles) < len(plan) / 2                              # the single-view groups stay occasional


def test_camera_plan_takes_its_own_weights():
    cfg = RaceRoomSettings()
    main = rr.camera_plan(600, cfg, weights=cfg.main_weights)
    assert {c.group for c in main} == {"driving"}
    inset = rr.camera_plan(3600, cfg, seed=2, weights=cfg.inset_weights, angles=rr.inset_angles(cfg))
    assert {c.group for c in inset} == {"external", "cycle", "onboard", "driving"}       # every kind of camera...
    assert {c.presses for c in inset if c.group == "driving"} == {1, 2, 3}                # ...Hood, Nose, Chase, never the cockpit
    assert {c.presses for c in inset if c.group == "onboard"} == set(range(1, 11))
    swapped = RaceRoomSettings(main_weights={"external": 1}, inset_weights={"driving": 1}, inset_angles={"driving": [4]})
    assert {c.presses for c in rr.camera_plan(300, swapped, weights=swapped.inset_weights, angles=rr.inset_angles(swapped))} == {4}


def _marks(start: float, speed: float, n: int = 400):
    """Progress marks of a driver running at `speed` per second from raw time `start` (progress 0 at the first mark)."""
    return [(start + i * 0.25, i * 0.25 * speed) for i in range(n)]


def test_align_cuts_two_passes_to_the_same_moment():
    main = rr.Recording("a.mkv", offset=5.0, duration=80.0, plan=[], marks=_marks(5.0, 0.1))
    # the second pass started playing 2 s of replay time earlier (progress already 0.2 at its first mark)
    inset = rr.Recording("b.mkv", offset=6.0, duration=80.0, plan=[],
                         marks=[(t, p + 0.2) for t, p in _marks(6.0, 0.1)])
    main_start, inset_start, dur = rr.align(main, inset)
    # main raw 5.0 is replay time 0; inset raw 6.0 is replay time 2, so the inset must start 2 s later in the replay: it has
    # nothing before replay time 2, so the main picture starts 2 s later and the inset at its very first moment
    assert abs(main_start - 7.0) < 0.3 and abs(inset_start - 6.0) < 0.3
    assert dur <= 80.0 - 1.5


def test_align_falls_back_without_marks():
    main = rr.Recording("a.mkv", 5.0, 60.0, [], [])
    inset = rr.Recording("b.mkv", 7.0, 50.0, [], [])
    assert rr.align(main, inset) == (5.0, 7.0, 50.0)


def test_inset_command_puts_the_second_recording_in_the_top_right():
    from driverdirector import compose
    cmd = compose.build_cinematic_command("a.mkv", "o.mp4", 5.0, 60.0, None, size=(3440, 1440), letterbox=0.0, grade="none",
                                          inset="b.mkv", inset_offset=2.5, inset_size=0.3)
    assert cmd.count("-i") == 2 and "b.mkv" in cmd and "2.500" in cmd
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "overlay=W-w-" in graph and "scale=1032:" in graph and "[0:a]" in graph


def test_main_picture_is_cockpit_views_without_chase():
    cfg = RaceRoomSettings()
    plan = rr.camera_plan(1000, cfg, weights=cfg.main_weights)
    assert {c.group for c in plan} == {"driving"}
    assert {c.presses for c in plan} == {4}                         # the Cockpit, the view from inside the car, every time


def test_driving_camera_counts_presses_from_where_it_is():
    game = rr.RaceRoomGame()
    sent = []
    game.press = lambda name, hold=0.08: sent.append(name)
    game.camera(rr.Cue(0, "driving", "INS", 4))                    # from elsewhere: Home, then four steps to the cockpit
    assert sent == ["HOME", "INS", "INS", "INS", "INS"]
    sent.clear()
    game.camera(rr.Cue(10, "driving", "INS", 1))                   # cockpit (4) -> hood (1) is one step round
    assert sent == ["INS"]
    sent.clear()
    game.camera(rr.Cue(20, "driving", "INS", 4))                   # hood -> cockpit is three
    assert sent == ["INS"] * 3
    sent.clear()
    game.camera(rr.Cue(30, "external", "PGDN", 1))
    game.camera(rr.Cue(40, "driving", "INS", 2))
    assert sent == ["PGDN", "HOME", "INS", "INS"]


def test_the_cycle_key_starts_from_an_external_camera():
    """End only steps through the external cameras once one is on: from the start camera (the cockpit) PGDN comes first."""
    game = rr.RaceRoomGame()
    sent = []
    game.press = lambda name, hold=0.08: sent.append(name)
    game.camera(rr.Cue(0, "cycle", "END", 2))
    assert sent == ["PGDN", "END", "END"]
    sent.clear()
    game.camera(rr.Cue(16, "cycle", "END", 1))                     # already on an external camera
    assert sent == ["END"]


def test_kerbapex_overlay_box_sits_in_its_corner():
    g = rr.kerbapex_layout(3440, 1440, 0.24, "bottom-right")
    assert g["w"] == 825 and g["h"] == 541 and g["alignment"] == 10 and g["x"] > 3300 and g["y"] > 1300
    t = rr.kerbapex_layout(1920, 1080, 0.2, "top-left")
    assert t["alignment"] == 5 and t["x"] < 100 and t["y"] < 100


def test_race_day_counts_from_the_week_start():
    from pathlib import Path
    from driverdirector.config import RaceRoomSettings, YouTubeSettings
    cfg = RaceRoomSettings(week_start="2026-11-16", driver="A B")
    mk = lambda name: rr.ReplayInfo(path=Path(name + ".Vcr"), name=name, track="Circuit Zandvoort", session="Race", car="X")
    assert rr.race_day(mk("2026-11-16 Zandvoort_1"), cfg)[:2] == (1, 1)
    assert rr.race_day(mk("2026-11-22 Zandvoort_1"), cfg)[:2] == (7, 1)
    assert rr.race_day(mk("2026-11-23 Zandvoort_1"), cfg)[:2] == (1, 2)
    assert rr.race_day(mk("Zandvoort_1"), cfg) == (0, 0, "")
    d = rr.draft(mk("2026-11-18 Zandvoort_1"), cfg, YouTubeSettings())
    assert "| Race Day 3 |" in d["title"] and "Race day 3 of this week's tracks, Wednesday 18 November 2026." in d["description"]
    long = rr.draft(rr.ReplayInfo(path=Path("x.Vcr"), name="2026-11-16 x", track="Circuit de Spa-Francorchamps - Modern Grand Prix " * 2,
                                  session="Race", car="X"), cfg, YouTubeSettings())
    assert len(long["title"]) <= 100 and "Racing Experience" not in long["title"]


def test_align_ignores_the_standing_grid():
    # both passes sit on the grid (progress 0) for a while, then run; the first pass waited 40 s there, the second 10 s
    grid1 = [(5.0 + i * 0.25, 0.0) for i in range(160)]
    run1 = [(45.0 + i * 0.25, i * 0.25 * 0.1) for i in range(1, 800)]
    grid2 = [(6.0 + i * 0.25, 0.0) for i in range(40)]
    run2 = [(16.0 + i * 0.25, i * 0.25 * 0.1) for i in range(1, 800)]
    main = rr.Recording("a.mkv", offset=5.0, duration=240.0, plan=[], marks=grid1 + run1)
    inset = rr.Recording("b.mkv", offset=6.0, duration=210.0, plan=[], marks=grid2 + run2)
    main_start, inset_start, dur = rr.align(main, inset)
    # the race starts at main raw 45 and inset raw 16: the inset runs 29 s ahead of the main file
    assert abs((inset_start - main_start) - (16.0 - 45.0)) < 0.3


def test_the_leaderboard_order_keeps_the_finishers_in_finishing_order():
    from driverdirector.raceroom_overlay import on_track_order
    from driverdirector.raceroom_telemetry import DriverTelemetry, TelemetryFrame

    def d(name, place, laps, dist, status):
        return DriverTelemetry(0, name, place, place, dist, 0.1, 0, 0, 0, 1, laps, True, [-1] * 3, [-1] * 3, 0, 0, False,
                               0, 30.0, 0, status)
    tf = TelemetryFrame("T", "L", [d("Winner", 1, 10, 50.0, 1), d("Second", 2, 10, 900.0, 1), d("Third", 3, 9, 3000.0, 0),
                                   d("Fourth", 4, 9, 3100.0, 0)])
    assert [x.name for x in on_track_order(tf)] == ["Winner", "Second", "Fourth", "Third"]


def test_a_run_sets_full_screen_and_keeps_the_rest():
    xml = (b'<?xml version="1.0"?>\n<root>\n  <screenWidth type="uint32">1280</screenWidth>\n'
           b'  <screenHeight type="uint32">720</screenHeight>\n  <screenRefreshRate type="int32">165</screenRefreshRate>\n'
           b'  <windowMode type="int32">0</windowMode>\n  <monitor type="int32">0</monitor>\n</root>\n')
    out = rr.RaceRoomGame.video_graphics(xml, 2, 3440, 1440).decode()
    assert '<windowMode type="int32">2</windowMode>' in out
    assert '<screenWidth type="uint32">3440</screenWidth>' in out and '<screenHeight type="uint32">1440</screenHeight>' in out
    assert '<screenRefreshRate type="int32">165</screenRefreshRate>' in out and '<monitor type="int32">0</monitor>' in out


def test_a_busy_game_is_waited_for_not_taken_for_another_window():
    assert rr.RaceRoomGame._hung_game("RaceRoom Racing Experience (Not Responding)")
    assert not rr.RaceRoomGame._hung_game("Claude")
    assert not rr.RaceRoomGame._hung_game("Notepad (Not Responding)")


def test_a_run_records_at_ultra_with_motion_blur_and_keeps_visible_cars():
    xml = (b'<root>\r\n  <overallDetailLevel type="uint32">7</overallDetailLevel>\r\n'
           b'  <multiSampleLevel type="uint32">4</multiSampleLevel>\r\n  <enableMotionBlur type="bool">false</enableMotionBlur>\r\n'
           b'  <allowCarShadow type="bool">false</allowCarShadow>\r\n'
           b'  <allowedMotionBlurDetail type="int32">0</allowedMotionBlurDetail>\r\n'
           b'  <motionBlurType type="int32">0</motionBlurType>\r\n  <visibleCars type="int32">59</visibleCars>\r\n'
           b'  <sharpeningFactor type="float32">0.29999998</sharpeningFactor>\r\n</root>\r\n')
    out = rr.RaceRoomGame.video_graphics(xml, 0, 3440, 1440).decode()
    for want in ('<overallDetailLevel type="uint32">5<', '<multiSampleLevel type="uint32">8<',
                 '<enableMotionBlur type="bool">true<', '<allowCarShadow type="bool">true<',
                 '<allowedMotionBlurDetail type="int32">3<', '<motionBlurType type="int32">1<',
                 '<visibleCars type="int32">59<', '<sharpeningFactor type="float32">0.29999998<'):
        assert want in out
    assert out.count("\r\n") == xml.count(b"\r\n")


def test_the_users_display_settings_come_back(tmp_path, monkeypatch):
    f = tmp_path / "graphics_options.xml"
    f.write_bytes(b'<root><windowMode type="int32">0</windowMode></root>')
    monkeypatch.setattr(rr.RaceRoomGame, "_gfx_file", staticmethod(lambda: f))
    monkeypatch.setattr(rr.RaceRoomGame, "GFX_BACKUP", tmp_path / "backup.xml")
    monkeypatch.setattr(rr.RaceRoomGame, "_gfx_keep", None)
    g = rr.RaceRoomGame()
    g._keep_graphics()
    g._video_graphics()
    assert b">2<" in f.read_bytes() and (tmp_path / "backup.xml").exists()
    g._restore_graphics()
    assert f.read_bytes() == b'<root><windowMode type="int32">0</windowMode></root>' and not (tmp_path / "backup.xml").exists()
    # the next video of the same run sets full screen again: the copy on disk must be back before it does
    g._keep_graphics()
    g._video_graphics()
    assert (tmp_path / "backup.xml").read_bytes() == b'<root><windowMode type="int32">0</windowMode></root>'
    g._restore_graphics()
    # a run cut off mid-way: the next one takes the user's copy from the backup, not the full-screen file
    monkeypatch.setattr(rr.RaceRoomGame, "_gfx_keep", None)
    (tmp_path / "backup.xml").write_bytes(b"user")
    f.write_bytes(b"video")
    g._keep_graphics()
    assert rr.RaceRoomGame._gfx_keep == b"user"
