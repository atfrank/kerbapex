"""Takes the pictures for the tutorial (docs/tutorial/img): the real KerbApex panel, dashboards and overlay, with made-up data.

  python packaging/tutorial_shots.py [panel | race | dashboard | overlay | director]        (nothing named: all; dashboard takes two minutes)

It uses its own data folder and port (6491), like check_panel.py, so your settings, races and recordings are never read, and your running
StintRadio is not touched. Beside each picture of the panel a .json holds where every button is, for the numbers in the tutorial.
The panel's window is opened behind all others. Do not run it while you drive.
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
OUT = HOME / "docs" / "tutorial" / "img"
PORT, HIDE = 6491, 0x08000000
# parts of the panel worth showing: (left, top, width, height), 0 for all of it
CROP = {"panel-control": (0, 0, 0, 822), "panel-overlay": (0, 0, 0, 706), "panel-settings": (0, 0, 0, 912), "panel-tools-tips": (0, 0, 0, 500),
        "panel-tools-briefing": (36, 366, 1280, 200), "panel-tools-check": (36, 366, 1280, 200), "panel-tools-sims": (36, 366, 1280, 500),
        "panel-studio-recording": (0, 0, 0, 482), "panel-logs": (0, 0, 0, 580), "panel-improve": (0, 0, 0, 830)}
TMP = Path(tempfile.mkdtemp(prefix="kerbapex_tutorial_"))
os.environ["STINTRADIO_DATA"] = str(TMP)                      # before anything is imported
os.environ["APPDATA"] = str(TMP)
os.environ.pop("ELEVENLABS_API_KEY", None)
sys.path[:0] = [str(HOME), str(HOME.parent / "DriverDirector")]
(TMP / "audio.log").write_text("""20:31:04.120 play lap (master6/9b1c44e07a52d318.wav, prio 1)
20:31:05.120 done lap
20:31:08.402 play plan (master6/2f6a90d1c37be845.wav, prio 1)
20:31:09.402 done plan
20:31:21.655 play brake (master6/brake~2.wav, prio -1)
20:31:22.655 done brake
20:31:22.914 play throttle (master6/throttle~1.wav, prio -1)
20:31:23.914 done throttle
20:32:02.118 play gap (master6/c4417be2093fd6a1.wav, prio 1)
20:32:03.118 done gap
20:32:40.506 play place (master6/71e0a3d95c28bf64.wav, prio 1)
20:32:41.506 done place
""", encoding="utf-8")
(TMP / "settings.json").write_text(json.dumps({"port": PORT, "live": {
    "game": "demo", "voice": False, "countdown": "off", "talk": "quiet", "ptt": False, "listen": False, "lan": False, "duck_game_db": 0,
    "voice_engine": "elevenlabs", "build_requests": False}}), encoding="utf-8")
# what the panel shows instead: a set-up somebody could have
SHOWN = {"game": "auto", "driver_name": "Alex", "engineer_name": "Sam", "voice_engine": "kokoro", "talk": "normal", "countdown": "focus",
         "ptt": True, "ptt_button": "joy1:5", "lan": True}
SERVER = ("import sys; sys.path[:0]=[{0!r},{1!r}]; from stintradio import voicewindow, __main__ as m; voicewindow.start=lambda *a: None; "
          "sys.exit(m.main(['--start']))").format(str(HOME), str(HOME.parent / "DriverDirector"))
REPLAYS = [("Monza Grand Prix Race 14.03.2027", "Race", 21.4, "3 / 22", "GT3 Alpha"), ("Monza Grand Prix Qualify 14.03.2027", "Qualify", 11.0, "5 / 22", "GT3 Alpha"),
           ("Spa Francorchamps Race 12.03.2027", "Race", 18.2, "7 / 24", "GT3 Alpha"), ("Suzuka Grand Prix Race 10.03.2027", "Race", 16.8, "1 / 18", "Touring Beta"),
           ("Zandvoort Race 08.03.2027", "Race", 17.5, "4 / 20", "Touring Beta"), ("Hockenheimring Race 05.03.2027", "Race", 15.9, "9 / 26", "GT3 Alpha")]
TIPS = {"lines": ["Brake bias: the fronts lock first in turns 1 and 8. Move it a click towards the rear.",
                  "Shift up at about 7,150 rpm in 2nd, 7,250 in 3rd and 7,300 in 4th: you are 200 rpm late in 3rd.",
                  "Turn 5: your minimum speed is 4 km/h under your best lap. Release the brake a little earlier."]}
BRIEF = {"track": "Monza Grand Prix", "car": "GT3 Alpha", "text": "Alex, twenty minutes here. The time to beat is a one forty-seven two. At turn four you tend to brake "
         "about ten metres early, so go a touch deeper. At turn eight, wait with the throttle until the car is straight.",
         "pointers": [{"name": "Turn 4", "habit": "braking early", "loss": 0.21, "laps": 14}, {"name": "Turn 8", "habit": "throttle too early, then lifting", "loss": 0.16, "laps": 14}]}


DAY = 86400
IMPROVE = {"on": True, "busy": "", "error": "", "can_build": True, "reviews_today": 1, "reviews_a_day": 6, "builds_today": 0, "builds_a_day": 1,
           "trying": {"state": "trying", "trials": [{}], "label": "gap calls at least 90 seconds apart",
                      "found": "The gap behind was called four times a lap, and nearly all of those were repeats.",
                      "say": "I read you the gap four times a lap. Next time I'll give it to you about once a lap."},
           "history": [{"at": 1805056260, "result": "kept", "label": "the same tyres call not again within 400 seconds",
                        "why": "repeated tyres calls in ten laps: from 9.2 to 1.4"},
                       {"at": 1805056260 - 2 * DAY, "result": "taken back", "label": "turn calls 2 seconds earlier",
                        "why": "late turn calls in ten laps: from 3.1 to 2.9, not clearly better"}]}


def driving() -> bool:
    import urllib.request
    try:
        return json.loads(urllib.request.urlopen("http://127.0.0.1:6420/api/state", timeout=2).read()).get("status") == "driving"
    except OSError:
        return False


# ---- a picture of one window, also when others cover it ----------------------------------------------------------------

def grab(hwnd: int, path: Path) -> tuple:
    from ctypes import wintypes as W
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    for f in (u.GetWindowDC, g.CreateCompatibleDC, g.CreateCompatibleBitmap):
        f.restype = ctypes.c_void_p
    r = W.RECT()
    u.GetWindowRect(W.HWND(hwnd), ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    dc = ctypes.c_void_p(u.GetWindowDC(W.HWND(hwnd)))
    mem = ctypes.c_void_p(g.CreateCompatibleDC(dc))
    bmp = ctypes.c_void_p(g.CreateCompatibleBitmap(dc, w, h))
    g.SelectObject(mem, bmp)
    u.PrintWindow(W.HWND(hwnd), mem, 2)
    head = (ctypes.c_int32 * 10)(40, w, -h, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mem, bmp, 0, h, buf, head, 0)
    g.DeleteObject(bmp), g.DeleteDC(mem), u.ReleaseDC(W.HWND(hwnd), dc)
    cx, cy, cw, ch = CROP.get(path.stem, (0, 0, 0, 0))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{w}x{h}", "-i", "-", "-vf", f"crop={cw or w}:{ch or h}:{cx}:{cy}", "-frames:v", "1", "-pix_fmt", "rgb24", str(path)],
                   input=buf.raw, creationflags=HIDE, check=True)
    return r.left, r.top, w, h


def places(root, left: int, top: int) -> list:
    """Every visible part of the window: what it says and where it is in the picture."""
    out = []

    def walk(w) -> None:
        for c in w.winfo_children():
            if not c.winfo_ismapped() or c.winfo_toplevel() is not root:
                continue
            try:
                text = str(c.cget("text"))
            except Exception:                                 # noqa: BLE001  (a part without text)
                text = ""
            out.append({"kind": c.winfo_class(), "text": text, "x": c.winfo_rootx() - left, "y": c.winfo_rooty() - top, "w": c.winfo_width(), "h": c.winfo_height()})
            walk(c)
    walk(root)
    return out


# ---- the panel ---------------------------------------------------------------------------------------------------------

def panel() -> None:
    from tkinter import ttk
    from stintradio import gui, housekeeping, livecapture as LC, livecapture_setup as RS, livecapture_tab, recordings, studio, studio_tab
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    LC.spawn = lambda *a: None                                # nothing is recorded, uploaded or started from here
    LC.request_start = LC.request_stop = lambda: None
    RS.installed_obs, RS.is_ready = lambda: Path("C:/OBS"), lambda *a: True
    status: dict = {"state": "waiting", "message": "Waiting for a race. Ready.", "at": 1, "notes": [], "seconds": 1287, "why": "the race is over",
                    "file": "RaceRoom Racing Experience_2027.03.14-20.31.mp4"}
    LC.read_status = lambda now=None: status
    recordings.read_move = lambda now=None: ""
    studio.available = lambda: True
    livecapture_tab.RecordBox._tool = lambda self, *a: {"channel": "Your channel", "client": True, "next": ""}

    def replays(self) -> None:
        self.replays = [dict(zip(("name", "session", "minutes", "place", "car"), r)) for r in REPLAYS]
        self._fill()
        self.table.selection_set(REPLAYS[0][0])
        self.state.set(f"{len(REPLAYS)} replays.")
    studio_tab.StudioTab.refresh = replays
    gui.game_running = lambda exe: exe == "RRRE64.exe"
    housekeeping.processes = lambda: []
    gui.lan_address = lambda port=6420: "http://192.168.1.20:6420/race"
    gui.Panel._front = lambda self: None
    real = gui.Api.safe

    def safe(self, method, path, body=None, timeout=2.5):
        if path.startswith("/api/tips"):
            return TIPS
        if path.startswith("/api/briefing"):
            return BRIEF
        if path == "/api/improve":
            return IMPROVE
        got = real(self, method, path, body, timeout)
        if path == "/api/settings" and method == "GET" and got:
            got["live"].update(SHOWN)
            got["recording"].update({"auto": "race", "mic": True, "camera": True, "camera_device": "C920", "move_to": "D:\\Videos\\KerbApex"})
        if path == "/api/overlay" and got:
            got["alive"] = True
        if path == "/api/health" and got:
            got["voice_engine"] = SHOWN["voice_engine"]
        return got
    gui.Api.safe = safe
    p = gui.Panel()
    p.withdraw()
    p.settings.live.lan = True
    box = p.studio_tab.record_box
    for key, value in {"auto": livecapture_tab.AUTO["race"], "mic": True, "camera": True, "camera_device": "C920", "move_to": "D:\\Videos\\KerbApex"}.items():
        box.v[key].set(value)
    p.load_form()
    u = ctypes.windll.user32
    u.GetParent.argtypes, u.GetParent.restype = [ctypes.c_void_p], ctypes.c_void_p
    p.geometry("1330x960+20+20")
    p.update_idletasks()
    hwnd = u.GetParent(p.winfo_id())
    u.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)      # at the bottom, not activated

    def shot(name: str) -> None:
        text = p.tools_tab.text.get("1.0", "end-1c")
        if str(TMP) in text:                                  # the throwaway folder is nobody's
            p.tools_tab.show(text.replace(str(TMP), "%APPDATA%"))
        p.update()
        left, top, w, h = grab(hwnd, OUT / f"{name}.png")
        (OUT / f"{name}.json").write_text(json.dumps({"w": w, "h": h, "parts": places(p, left, top)}, indent=0, ensure_ascii=False), encoding="utf-8")
        print(name, w, h, flush=True)

    def tab(n: int, title: str, before=None) -> list:
        return [(1.6, lambda: (p.book.select(n), before and before())), (1.4, lambda: shot(title))]
    tools = p.tools_tab

    def recording() -> None:
        status.update(state="recording", message="", seconds=754, bytes=int(17.6 * LC.GB), free_gb=128, lost={"lost": 0, "frames": 45240}, at=2)
    steps = [(6.0, lambda: None), *tab(0, "panel-control"), *tab(1, "panel-overlay"), *tab(2, "panel-settings"), *tab(3, "panel-tools-tips", tools.tips),
             *tab(3, "panel-tools-briefing", tools.briefing), *tab(3, "panel-tools-sims", tools.sims),
             *tab(3, "panel-tools-check", tools.check_setup), (4.0, lambda: shot("panel-tools-check")), *tab(4, "panel-studio"),
             *tab(4, "panel-studio-recording", recording), *tab(5, "panel-improve", p.improve_tab._ask), *tab(6, "panel-logs", lambda: p.log_choice.set("audio.log"))]

    def step() -> None:
        if not steps or driving():
            print("stopped: driving" if steps else "panel done", flush=True)
            return p._close()
        wait, do = steps.pop(0)
        p.after(int(wait * 1000), lambda: (do(), step()))

    def failed(*error) -> None:
        import traceback
        traceback.print_exception(*error)
        p._close()
    p.report_callback_exception = failed
    step()
    p.mainloop()


# ---- the web pages -----------------------------------------------------------------------------------------------------

def browser() -> str:
    return next(p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                            r"C:\Program Files\Google\Chrome\Application\chrome.exe") if Path(p).exists())


def page(url: str, name: str, size: str) -> None:
    subprocess.run([browser(), "--headless=new", "--disable-gpu", f"--user-data-dir={TMP / name}", f"--window-size={size}", "--hide-scrollbars",
                    "--virtual-time-budget=7000", f"--screenshot={OUT / (name + '.png')}", url], capture_output=True, timeout=90, creationflags=HIDE)
    print(name, (OUT / f"{name}.png").exists(), flush=True)


def race() -> None:
    mock = ("import sys; sys.path.insert(0, {0!r}); import mock_race as m; first = m.Mock.__init__\n"
            "def made(self): first(self); self.svc.said_text.append('Good lap. Two tenths off the leader. Most of it in turn three: brake ten metres later.')\n"
            "m.Mock.__init__ = made; sys.exit(m.main())").format(str(HOME.parent / "dev-plugin" / "scripts"))
    env = {k: v for k, v in os.environ.items() if k != "STINTRADIO_DATA"} | {"STINTRADIO_DATA": "off"}
    for name, size, port in (("race-laptop", "1366x768", 6496), ("race-phone", "500x1260", 6495)):
        subprocess.run([sys.executable, "-c", mock, "--port", str(port), "--shot", str(OUT / f"{name}.png"), "--size", size.replace(",", "x"), "--after", "6"],
                       creationflags=HIDE, timeout=120, env=env, capture_output=True)
        print(name, (OUT / f"{name}.png").exists(), flush=True)


def director() -> None:
    """DriverDirector's page with its built-in made-up race."""
    code = ("import sys; sys.path.insert(0, {0!r}); from driverdirector import config as c, __main__ as m; "
            "c.Settings.model_fields['overlay_port'].default = 6493; c.Settings.model_rebuild(force=True); sys.exit(m.main(['--demo', '--no-browser']))").format(
        str(HOME.parent / "DriverDirector"))
    log = open(TMP / "director.txt", "w")
    d = subprocess.Popen([sys.executable, "-c", code], cwd=str(TMP), creationflags=HIDE, stdout=log, stderr=subprocess.STDOUT)
    try:
        time.sleep(6)
        page("http://127.0.0.1:6493/", "driverdirector", "1366,1500")
    finally:
        subprocess.run(["taskkill", "/PID", str(d.pid), "/T", "/F"], capture_output=True, creationflags=HIDE)
        print((TMP / "director.txt").read_text()[-400:])


# ---- the overlay -------------------------------------------------------------------------------------------------------

def overlay() -> None:
    sys.path.insert(0, str(HOME.parent / "dev-plugin" / "scripts"))
    import overlay_preview as op
    from stintradio import overlay_scene as sc
    from stintradio.overlay_gdip import Canvas

    def paint(name: str, w: int, h: int, theme="dark", edit=False, border=True, model=None) -> None:
        c = Canvas(w, h)
        m = model or op.driving()
        c.paint("k", [("rect", 0, 0, w, h, 0, (38, 44, 54, 255) if theme == "dark" else (225, 230, 236, 255), None, 0, False)] + sc.static_items(w, h, m.track, border),
                sc.dynamic_items(m, w, h, theme, edit))
        c.save_png(OUT / f"{name}.png")
        c.close()
        print(name, flush=True)
    paint("overlay-default", 960, 630)
    for name, w, h in op.SHAPES[:4]:
        paint(f"overlay-{name}", w, h)
    paint("overlay-light", 640, 420, theme="light")
    paint("overlay-edit", 640, 420, edit=True)
    for name, ahead in (("overlay-guide", 118.0), ("overlay-brake-now", 0.0)):
        m = op.driving()
        m.guide = {"n": 3, "ahead": ahead, "now": ahead == 0, "look": "medium left", "gear": 3, "mark": None}
        paint(name, 640, 420, model=m)


def main() -> int:
    what = sys.argv[1:] or ["panel", "race", "dashboard", "overlay", "director"]
    if driving():
        print("You are driving; later.")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    if "overlay" in what:
        overlay()
    if "director" in what:
        director()
    server = subprocess.Popen([sys.executable, "-c", SERVER], cwd=str(TMP), creationflags=HIDE | 0x4000, stdout=open(TMP / "server.txt", "w"), stderr=subprocess.STDOUT) if {"panel", "dashboard"} & set(what) else None
    began = time.monotonic()
    try:
        if "race" in what:
            t = threading.Thread(target=race)
            t.start()
        if "panel" in what:
            panel()
        if "race" in what:
            t.join()
        if "dashboard" in what:
            time.sleep(max(0.0, 112 - (time.monotonic() - began)))        # the demo car needs a whole lap before there is a reference
            if not driving():
                page(f"http://127.0.0.1:{PORT}/", "dashboard", "1366,900")
    finally:
        if server:
            subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], capture_output=True, creationflags=HIDE)
            print((TMP / "server.txt").read_text()[-600:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
