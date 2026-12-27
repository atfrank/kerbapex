from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
import webbrowser

from .config import Settings
from .director import Director


def make_source(demo: bool, focus_provider=None):
    """Prefer LMU's native shared memory; fall back to the rF2 plugin buffers."""
    if demo:
        from .sources.simulator import Simulator
        return Simulator()
    from .sources.lmu_native import LMUSharedMemory
    try:
        return LMUSharedMemory(focus_provider)
    except OSError:
        from .sources.rf2shm import RF2SharedMemory
        return RF2SharedMemory()


def cmd_doctor() -> int:
    from .sources import rf2shm
    rep = rf2shm.layout_report()
    ok = rep["vehicle_size"] == rep["vehicle_expected"] and rep["info_size"] == rep["info_expected"]
    print("struct layout:", rep, "OK" if ok else "MISMATCH")
    s = Settings()
    from .lmu_api import LMUClient
    from .sources.lmu_native import LMUSharedMemory
    api = LMUClient(s.rest_url)
    print("REST API:", "reachable" if api.reachable() else "NOT reachable", "| replay active:", api.replay_active())
    try:
        src = LMUSharedMemory(api.focus)
        fr = src.poll()
        print("LMU_Data shared memory: connected, layout", src.check() or "OK",
              f"| {len(fr.cars)} cars, t={fr.t:.1f}, phase={fr.phase}, focus={fr.focus_id}" if fr else "| no session data")
    except Exception as e:
        print("LMU_Data shared memory: not available -", e)
    from .obs import Obs
    print("OBS:", Obs(s.obs).status())
    return 0


def _open_telemetry(wait: float = 90.0):
    """The game's shared memory, tried again for a while (the game may still be starting); None if it never appears."""
    import time
    from .raceroom_telemetry import R3EMemory
    end = time.monotonic() + wait
    while True:
        try:
            m = R3EMemory()
            print("telemetry: open", flush=True)
            return m
        except OSError as e:
            if time.monotonic() > end:
                print(f"telemetry: NOT available ({e})", flush=True)
                return None
            time.sleep(3)


def _video_length(video: str) -> float:
    import subprocess
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                                capture_output=True, text=True, check=True).stdout.strip() or 0)


def _rr_youtube_ready(s) -> None:
    """Fail now, before an hour of recording, if the upload at the end could not work."""
    from . import youtube
    if not youtube.channel_name(s.youtube):
        raise youtube.YouTubeError("YouTube is not connected (the sign-in expired or was revoked): run `dd youtube connect`, "
                                   "approve in the browser, then start again")


def _rr_upload(s, video: str, d: dict, privacy: str) -> dict:
    import json
    from . import youtube
    shown = [0.0]

    def prog(done, total):
        if time.time() - shown[0] > 30:
            shown[0] = time.time()
            print(f"uploaded {done / max(total, 1):.0%}", flush=True)
    res = youtube.upload(s.youtube, video, d["title"], d["description"], privacy=privacy, tags=d["tags"], progress=prog)
    print(json.dumps({"title": d["title"], **res}, indent=2), flush=True)
    return res


VOICED: set[str] = set()                              # videos that got their commentary


def _commentary_dir(video: str) -> Path:
    """Where a video's commentary scenes, script and voice are kept."""
    return Path.home() / "StintRadioData" / "video_runs" / "commentary" / Path(video).stem


def _rr_make(s, info, args: list[str], keep: tuple = ()) -> str:
    """Make the video of one replay: play it in the game (once, or twice for the box of other views), record it with OBS,
    cut it. Only the finished video is kept. Returns its path."""
    from . import raceroom as rr
    from .obs import Obs
    cfg = s.raceroom
    if "--start" in args:
        cfg.t_start = float(args[args.index("--start") + 1]) * 60
    if "--minutes" in args:
        cfg.t_end = cfg.t_start + float(args[args.index("--minutes") + 1]) * 60
    out = s.obs.output_dir or str(Path.home() / "Videos" / "DriverDirector")
    two = cfg.inset and "--no-inset" not in args     # the standard video: onboard main picture + other views in a box
    length = (min(info.duration, cfg.t_end) if cfg.t_end else info.duration) - max(0.0, cfg.t_start)
    free = rr.check_space(out, length, 2 if two else 1, make_room="--make-room" in args, keep=keep,
                          say=lambda m: print(m, flush=True))    # a full drive stops OBS part-way: refuse before starting
    print(f"space: {free / rr.GB:.0f} GB free, about {rr.space_needed(length, 2 if two else 1) / rr.GB:.0f} GB needed", flush=True)
    obs = Obs(s.obs)
    if "--keep-obs" not in args:                      # an OBS that had a recording cut short can hang on the next start
        print("starting a fresh OBS", flush=True)
        obs.fresh()
    game = rr.RaceRoomGame(cfg.process, cfg.window_mode)
    srv = live = None
    url = ""
    if cfg.overlay and "--no-overlay" not in args:   # the leaderboard: the LMU overlay page, fed from the telemetry
        from .raceroom_overlay import LiveOverlay, OverlayServer
        srv = OverlayServer(cfg.overlay_port, alpha=cfg.overlay_alpha)
        srv.start()
        url = srv.url(*obs._canvas(), cfg.overlay_zoom)
        live = LiveOverlay(cfg.driver, srv.push)
    rec = inset = None
    video = ""
    try:
        rr.ensure_scene(obs, cfg, url)
        if url:                                       # reload the page now the server is up (else its stylesheet may be missing)
            time.sleep(1.5)
            obs.refresh_overlay(cfg.overlay_source)
            time.sleep(3)
        kurl = args[args.index("--kerbapex") + 1] if "--kerbapex" in args else ""
        if kurl:                                      # the KerbApex overlay (and, from the same address, its engineer) in the main picture
            rr.ensure_kerbapex(obs, cfg, kurl)
        else:
            obs.set_item_enabled(cfg.scene, cfg.kerbapex_source, False)
        if "--restart" in args:
            print("restarting RaceRoom", flush=True)
            game.restart()
        tmem = _open_telemetry()                      # only exists once the game runs, so open it after the restart
        say = lambda f, m: print(f"{f:4.0%} {m}", flush=True)
        rec = rr.record(info, game, obs, cfg, load="--no-load" not in args, telemetry=tmem,
                        live=live if tmem else None, progress=say,
                        weights=cfg.main_weights if two or "--cockpit" in args else None)
        print("recorded:", rec.raw, flush=True)
        if two:                                       # the same replay again, other cameras, no overlay
            print("second pass: other views", flush=True)
            obs.set_item_enabled(cfg.scene, cfg.kerbapex_source, False)      # the box of other views carries no overlay
            if srv:
                srv.push({"mode": "main", "tower": [], "focus": None, "race": None})
            game.restart()
            tmem = _open_telemetry()
            inset = rr.record(info, game, obs, cfg, load="--no-load" not in args, telemetry=tmem, progress=say,
                              seed=2, weights=cfg.inset_weights, angles=rr.inset_angles(cfg))
            print("recorded:", inset.raw, flush=True)
        if srv:
            srv.stop()
            srv = None
        video = rr.finish(info, rec, cfg, out, progress=lambda f, m="": print(f"finish {f:4.0%}", flush=True), inset=inset)
        print("video:", video, flush=True)
        scenes = []
        if cfg.commentary and "--no-commentary" not in args and rec.log:   # facts now, while the raw files are known
            from . import raceroom_commentary as rc
            start, _, length = rr.align(rec, inset) if inset else (rec.offset, 0.0, rec.duration)
            day, _, when = rr.race_day(info, cfg)
            about = dict(driver=cfg.driver, video_start=start, video_len=length, track=info.track, car=info.car,
                         field=info.players, day_text=f"Race day {day} of this week's tracks." if day else "",
                         earlier=rr.earlier_races(info, cfg), day=day,
                         final_place=info.finish if info.session.lower() == "race" else 0)
            try:
                rc.save_log(rec.log, _commentary_dir(video), **about)
            except (OSError, TypeError, ValueError) as e:      # only a keepsake: never in the way of the video
                print(f"telemetry not kept: {e}", flush=True)
            scenes = rc.build_scenes(rec.log, **about)
    finally:
        if srv:
            srv.stop()
        if "--keep-raw" not in args:                  # only finished videos are kept: raw files filled the drive (845 GB, 2026-11)
            for raw in rr.remove_raw(rec, inset):
                print("removed raw:", raw, flush=True)
        if "--stay" not in args:                      # a replay loops for ever: close the game when the video is made
            try:
                game.quit()
            except Exception:
                pass
    if scenes:                                        # voiced once the game is closed (Chatterbox needs the memory)
        from . import raceroom_commentary as rc
        work = _commentary_dir(video)
        rc.save_scenes(video, scenes, work)
        try:
            if rc.add_commentary(video, scenes, s.commentary, cfg.commentary_engine, work,
                                 say=lambda m: print(m, flush=True), voice=cfg.commentary_voice):
                VOICED.add(video)
                print("commentary: done", flush=True)
        except Exception as e:                        # never lose a finished video to the commentary
            print(f"COMMENTARY FAILED: {type(e).__name__}: {str(e)[-400:]}", flush=True)
            print(f"the scenes are kept: write lines.json next to {work / 'scenes.json'}, then raceroom voice", flush=True)
    return video


def _rr_last(s, args: list[str]) -> int:
    """last N [--join] [--upload] [--privacy P] [make options]: the videos of the newest N races, oldest first; with
    --join they become one video with chapters. Each race is tried twice."""
    from . import raceroom as rr
    n = int(args[1]) if len(args) > 1 and args[1].isdigit() else 1
    join, up = "--join" in args, "--upload" in args
    privacy = args[args.index("--privacy") + 1] if "--privacy" in args else "private"
    races = [r for r in rr.list_replays() if r.session == "Race"][:n][::-1]
    if not races:
        print("no race replays found")
        return 1
    print("plan: " + " | ".join(r.name for r in races), flush=True)
    if up:
        _rr_youtube_ready(s)
    rest = args[2:] if len(args) > 1 and args[1].isdigit() else args[1:]
    opts = [a for i, a in enumerate(rest)             # the make options, with their values (--start 4)
            if a not in ("--join", "--upload", "--privacy") and not (i and rest[i - 1] == "--privacy")]
    opts = opts if "--restart" in opts or "--no-load" in opts else opts + ["--restart"]
    videos, links = [], []
    for r in races:
        video = ""
        for attempt in (1, 2):
            try:
                t0, t1 = s.raceroom.t_start, s.raceroom.t_end
                video = _rr_make(s, r, opts, keep=tuple(videos))
                break
            except rr.SpaceError:
                raise
            except Exception as e:
                print(f"attempt {attempt} failed for {r.name}: {type(e).__name__}: {e}", flush=True)
                time.sleep(20)
            finally:
                s.raceroom.t_start, s.raceroom.t_end = t0, t1
        if not video:
            print(f"STOPPED: {r.name} could not be made", flush=True)
            return 1
        videos.append(video)
        if up and not join:
            d = rr.draft(r, s.raceroom, s.youtube, rr.find_report(r), length=_video_length(video), voice=video in VOICED)
            links.append(_rr_upload(s, video, d, privacy).get("url", ""))
    if join and len(videos) > 1:
        lengths = [_video_length(v) for v in videos]
        drafts = [rr.draft(r, s.raceroom, s.youtube, rr.find_report(r), length=n_) for r, n_ in zip(races, lengths)]
        d = rr.join_draft(drafts, lengths, [r.finish or 0 for r in races])
        out = str(Path(videos[0]).parent / f"RaceRoom_{races[-1].name[:10]}_{len(videos)}-races_{rr.slug(s.raceroom.driver)}.mp4")
        import shutil
        size = sum(Path(v).stat().st_size for v in videos)
        if shutil.disk_usage(Path(out).parent).free < size + 5 * rr.GB:
            raise rr.SpaceError(f"no room to join the videos: about {size / rr.GB:.0f} GB more is needed")
        print("joining", flush=True)
        rr.join_videos(videos, out)
        Path(out).with_suffix(".youtube.txt").write_text(d["title"] + "\n\n" + d["description"], encoding="utf-8")
        for v in videos:                              # the joined video is the finished one
            Path(v).unlink(missing_ok=True)
        print("video:", out, flush=True)
        if up:
            links.append(_rr_upload(s, out, d, privacy).get("url", ""))
    for u in links:
        print("link:", u, flush=True)
    return 0


def cmd_raceroom(args: list[str]) -> int:
    """RaceRoom mode from the command line (see raceroom.py). `make` plays the replay in the game and records it."""
    import json
    from . import raceroom as rr
    from .obs import Obs
    s = Settings.load()
    cmd = args[0] if args else "list"
    if cmd == "list":
        for r in rr.list_replays(include_best="--all" in args):
            print(f"{r.name:70} {r.session:11} {r.duration / 60:5.1f} min  P{r.finish or '-'}  {r.car}")
        return 0
    if cmd == "scene":
        obs = Obs(s.obs)
        print("added:", rr.ensure_scene(obs, s.raceroom) or "nothing (already set up)")
        return 0
    if cmd in ("make", "last"):
        from . import youtube
        try:
            if cmd == "last":
                return _rr_last(s, args)
            print("video:", _rr_make(s, rr.find_replay(args[1]), args[2:]))
            return 0
        except (rr.SpaceError, youtube.YouTubeError) as e:    # nothing was started: say why, plainly
            print(f"CANNOT START: {e}", flush=True)
            return 3
    if cmd == "upload":                               # upload VIDEO NAME [--privacy private|unlisted|public]
        import subprocess
        from . import youtube
        video, info = args[1], rr.find_replay(args[2])
        privacy = args[args.index("--privacy") + 1] if "--privacy" in args else "private"
        length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                                      capture_output=True, text=True, check=True).stdout.strip() or 0)
        voiced = (_commentary_dir(video) / "script.json").is_file()
        d = rr.draft(info, s.raceroom, s.youtube, rr.find_report(info), length=length, voice=voiced)
        shown = [0.0]

        def prog(done, total):
            if time.time() - shown[0] > 30:
                shown[0] = time.time()
                print(f"uploaded {done / max(total, 1):.0%}", flush=True)
        res = youtube.upload(s.youtube, video, d["title"], d["description"], privacy=privacy, tags=d["tags"], progress=prog)
        print(json.dumps({"title": d["title"], **res}, indent=2))
        return 0
    if cmd == "voice":                                # voice VIDEO: the commentary from a script written by hand (lines.json)
        from . import raceroom_commentary as rc
        work = _commentary_dir(args[1])
        video, scenes = rc.load_scenes(work)
        lines = json.loads((work / "lines.json").read_text(encoding="utf-8"))
        rc.add_commentary(video, scenes, s.commentary, s.raceroom.commentary_engine, work,
                          say=lambda m: print(m, flush=True), lines=lines, voice=s.raceroom.commentary_voice)
        print("commentary: done", flush=True)
        return 0
    if cmd == "draft":
        info = rr.find_replay(args[2])
        d = rr.draft(info, s.raceroom, s.youtube, rr.find_report(info), length=0.0)
        print(json.dumps(d, indent=2))
        return 0
    print("raceroom: list | scene | make NAME [--no-load] [--start M] [--minutes M] [--restart] [--stay] [--no-overlay] "
          "[--no-inset] [--cockpit] [--kerbapex URL] [--make-room] [--keep-raw] [--keep-obs] | "
          "last N [--join] [--upload] [--privacy private] [make options] | upload VIDEO NAME [--privacy private] | draft VIDEO NAME")
    return 2


MADDEN_OUT = Path(r"D:\Videos\Madden")


def cmd_madden(args: list[str]) -> int:
    """Madden mode (see madden.py): condensed games from Game Bar recordings, uploaded as YouTube drafts."""
    import json
    from . import madden, youtube
    s = Settings.load()
    cmd = args[0] if args else "list"

    def opt(name, default=""):
        return args[args.index(name) + 1] if name in args else default

    def find(name: str) -> Path:
        p = Path(name)
        if p.is_file():
            return p
        caps = sorted(Path(r"D:\Videos\Captures").glob("Madden*.mp4"))
        hits = [c for c in caps if name.lower() in c.name.lower()]
        if len(hits) != 1:
            raise SystemExit(f"no single recording matches {name!r}: {[c.name for c in hits] or 'none'}")
        return hits[0]
    if cmd == "list":
        for c in sorted(Path(r"D:\Videos\Captures").glob("Madden*.mp4")):
            done = len(list(MADDEN_OUT.glob(f"{c.stem} game *.mp4")))
            print(f"{c.name:50} {madden.compose.probe_duration(str(c)) / 60:5.1f} min  {f'{done} made' if done else ''}")
        return 0
    if cmd in ("games", "make", "upload"):
        # games NAME | make NAME [--matchups "Packers at 49ers;Packers at Seahawks"] [--only 2] [--upload] [--privacy P]
        src = find(args[1])
        names = [x.strip() for x in opt("--matchups").split(";")] if "--matchups" in args else []
        only = {int(x) for x in opt("--only").split(",")} if "--only" in args else None
        privacy = opt("--privacy", "private")
        last = [0.0]

        def prog(what):
            def cb(f):
                if time.time() - last[0] > 20:
                    last[0] = time.time()
                    print(f"{what} {f:.0%}", flush=True)
            return cb
        segs = madden.segments(madden.analyse(str(src), prog("reading the game")))
        spans = madden.games(str(src))
        parts = madden.split(segs, spans)
        length = madden.compose.probe_duration(str(src))
        for n, ((a, b), p) in enumerate(zip(spans, parts), 1):
            name = names[n - 1] if n <= len(names) else ""
            print(f"game {n}: {a / 60:.1f}-{min(b, length) / 60:.1f} min of the recording, {len(p)} stretches, "
                  f"{sum(y - x for x, y in p) / 60:.1f} min kept  {name}", flush=True)
        if cmd == "games":
            return 0
        up = "--upload" in args or cmd == "upload"
        if up:
            _rr_youtube_ready(s)
        for n, p in enumerate(parts, 1):
            if (only and n not in only) or not p:
                continue
            name = names[n - 1] if n <= len(names) else ""
            out = MADDEN_OUT / f"{src.stem} game {n}.mp4"
            if cmd == "make" or not out.is_file():
                madden.render(str(src), p, str(out), madden.title_lines(str(src), name), prog(f"rendering game {n}"))
                print("video:", out, flush=True)
            if up:
                d = madden.draft(str(src), p, s.youtube, name)
                cfg = s.youtube.model_copy(update={"synthetic_media_flag": False})    # nothing in it is AI-made
                res = youtube.upload(cfg, str(out), d["title"], d["description"], privacy=privacy, tags=d["tags"],
                                     progress=lambda done, total: prog("uploaded")(done / max(total, 1)))
                print(json.dumps({"title": d["title"], **res}, indent=2), flush=True)
        return 0
    print('madden: list | games NAME | make NAME [--matchups "Packers at 49ers;Packers at Seahawks"] [--only 1,2] '
          '[--upload] [--privacy private] | upload NAME [same options]')
    return 2


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "raceroom":                # its own options (--minutes ...) are not the server's
        return cmd_raceroom(argv[1:])
    if argv and argv[0] == "madden":
        return cmd_madden(argv[1:])
    ap = argparse.ArgumentParser(prog="driverdirector")
    ap.add_argument("command", nargs="?", default="serve", choices=["serve", "doctor", "raceroom"])
    ap.add_argument("rest", nargs="*", help="raceroom: list | scene | make NAME [--no-load] [--minutes M] | draft VIDEO NAME")
    ap.add_argument("--demo", action="store_true", help="use the built-in simulated race (no game needed)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    if a.command == "doctor":
        return cmd_doctor()
    if a.command == "raceroom":
        return cmd_raceroom(a.rest)

    import uvicorn
    from . import gameui
    from .camera import DryRunGame, RestGame
    from .obs import DryRunObs, Obs
    from .server import create_app

    s = Settings() if a.demo else Settings.load()
    if a.demo:
        from .lmu_api import DemoLMU
        d = Director(s, make_source(True), DryRunGame(), DryRunObs(), DemoLMU())
    else:
        d = Director(s, None, None, Obs(s.obs))
        d.game = RestGame(d.lmu, s.camera)
        def picture():                                # what OBS sees of the game, to verify the UI really toggled
            return gameui.screen_probe(d.obs.screenshot(s.obs.capture_source, 960))
        ui = gameui.UiController(probe=picture,
                                 shown=lambda: gameui.ui_shown(d.obs.screenshot(s.obs.capture_source, 960)))
        d.set_game_ui = ui.set
        d.ui_failure = lambda: ui.last_error
        d.ui_reset = ui.reset

        def screen_state() -> str:
            try:
                return "menu" if gameui.looks_like_main_menu(d.obs.screenshot(s.obs.capture_source, 480)) else "replay"
            except Exception:                         # OBS not connected or no picture: cannot tell, do not block
                return "unknown"
        d.screen_state = screen_state
        d.set_telemetry = lambda on: gameui.set_speedo(d.lmu, on)
        # the game stays in front afterwards: restoring the previous window can flip virtual desktops mid-recording
        d.panel_click = lambda x, y: gameui.click_game_at(x, y, restore=False)
        d.panel_scroll = lambda x, y, n: gameui.scroll_game_at(x, y, n, restore=False)
        d.panel_picture, d.panel_toggle = picture, gameui.middle_click_game
        d.source = make_source(False, d.lmu.focus)
    app = create_app(d)
    try:                                              # lets the Claude plugin find (and start) this install
        from .config import data_dir
        (data_dir() / "home.txt").write_text(str(Path(__file__).resolve().parent.parent), encoding="utf-8")
    except OSError:
        pass
    url = f"http://{a.host}:{s.overlay_port}"
    print(f"DriverDirector: control panel {url}/   OBS browser source {url}/overlay (1920x1080)")
    if not a.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=a.host, port=s.overlay_port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
