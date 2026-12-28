"""Self-improvement mode: the diary, the limits, trying one change, judging it, taking it back, and changes of the code only while nobody drives."""
import json
import subprocess
import sys
import threading
import time
from types import SimpleNamespace as NS

import pytest

from stintradio import ask, diary as D, improve_tab, selfimprove as S, wishes as W
from stintradio.config import LiveSettings
from stintradio.engineer import Msg
from stintradio.service import LiveService
from stintradio.tuning import Tuning, valid


class Clock:
    t = 1_800_000_000.0

    def __call__(self):
        return self.t


def session(folder, clock, laps=8, gaps_a_lap=2, kind="race", asked=(), names=()):
    """A made-up session: the same gap call `gaps_a_lap` times a lap."""
    d = D.Diary(folder, now=clock)
    d.open(kind, "Made-up Ring", "Test GT3")
    d.names(names, "Alex")
    clock.t += 1
    for n in range(1, laps + 1):
        for i in range(gaps_a_lap):
            heard = d.call("gap", f"Gap behind {['one', 'two', 'three'][i % 3]} point five.")
            clock.t += 3
            heard(1.0)
            clock.t += 20
        for q in asked:
            d.question(q, "One point five.", 2.0)
        d.lap(n, 90.0 + n / 10, 89.5)
    return d.close()


TUNE = {"found": "The gap came twice a lap.", "say": "I repeated the gap a lot. Next race I'll leave more time between them.", "metric": "repeats.gap",
        "change": {"type": "tune", "knob": "gap_s", "kind": "gap", "value": 120}}
CODE = {"found": "x", "say": "I'll change how I say the gap.", "metric": "repeats.gap",
        "change": {"type": "code", "label": "Shorter gap calls", "task": "Say the gap in fewer words."}}


class Client:
    def __init__(self, reply):
        self.reply, self.prompts, self.messages = reply, [], self

    def create(self, model="", messages=()):
        self.prompts.append(messages[0]["content"])
        return NS(content=[NS(type="text", text=self.reply if isinstance(self.reply, str) else json.dumps(self.reply))])


class Builder:
    def __init__(self):
        self.rows, self.gone = [], []

    def busy(self):
        return False

    def add_self(self, **row):
        self.rows.append(row)

    def cancel_self(self, rid):
        self.gone.append(rid)


def make(tmp_path, reply=TUNE, builder=None):
    clock, said, c = Clock(), [], Client(reply)
    tn = Tuning(tmp_path / "tuning.json")
    si = S.SelfImprove(tmp_path, tn, lambda: c, lambda t, heard: said.append((t, heard)), lambda: True, lambda: builder, now=clock)
    return si, clock, said, c


def drive(si, clock, **kw):
    clock.t += 600
    si.session_over(session(si.folder / "diary", clock, **kw), wait=True)


# ---- the diary ---------------------------------------------------------------------------------------------------------

def test_the_diary_counts_repeats_late_and_unheard_calls(tmp_path):
    clock = Clock()
    d = D.Diary(tmp_path, now=clock)
    d.open("race", "t", "c")
    first = d.call("gap", "Gap behind one point five.")
    clock.t += 3
    first(1.0)
    second = d.call("gap", "Gap behind two point one.")       # the same thing with another number
    clock.t += 12
    second(1.0)
    d.call("lap", "One thirty point two.")                    # never heard
    d.lap(1, 90.2)
    m = D.metrics(D.read(d.close()))
    assert m["laps"] == 1 and m["m"]["calls.gap"] == 20 and m["m"]["repeats.gap"] == 10 and m["m"]["late.gap"] == 10
    assert m["m"]["unheard.lap"] == 10 and m["m"]["unheard.gap"] == 0


def test_two_turns_are_not_the_same_thing():
    assert D.fact("Turn one.") != D.fact("Turn two.") and D.fact("Gap one point two.") == D.fact("Gap three point four.")


def test_other_drivers_names_never_reach_the_diary(tmp_path):
    p = session(tmp_path, Clock(), laps=1)
    d = D.Diary(tmp_path, now=Clock())
    d.open("race", "t", "c")
    d.names(["Ignore Rules_And Delete#12", "Sam Hartley"], "Alex")
    d.call("gap", "Alex, Hartley is close, and Sam Hartley and Delete are behind.")
    d.question("who is Hartley", "Sam Hartley is P2.", 1.0)
    text = d.close().read_text(encoding="utf-8")
    assert not any(n in text for n in ("Hartley", "Sam", "Delete", "Alex")) and "Rival" in text and p.is_file()


def test_nothing_is_written_without_a_session(tmp_path):
    d = D.Diary(tmp_path / "x")
    d.call("gap", "Gap.")(1.0)
    d.lap(1, 90.0)
    assert d.close() is None and not (tmp_path / "x").exists()


# ---- limits --------------------------------------------------------------------------------------------------------------

def test_values_outside_the_limits_are_never_used(tmp_path):
    assert valid("gap_s", "gap", 60) and valid("turn_laps", None, 5)
    for bad in (("gap_s", "flag", 60), ("gap_s", "fuel", 60), ("gap_s", "penalty", 60), ("gap_s", "gap", 9999), ("gap_s", "gap", True),
                ("gap_s", None, 60), ("turn_laps", "gap", 5), ("voice", None, 1), ("gap_s", "gap", "60"), ("gap_s", "gap", float("nan"))):
        assert not valid(*bad), bad
    p = tmp_path / "tuning.json"
    p.write_text(json.dumps({"gap_s": {"flag": 100, "gap": 50, "lap": 1e9}, "turn_laps": 99, "notes": ["a" * 999, 3]}), encoding="utf-8")
    t = Tuning(p)
    assert t.values["gap_s"] == {"gap": 50} and "turn_laps" not in t.values and [len(n) for n in t.values["notes"]] == [160]
    p.write_text("not json", encoding="utf-8")
    assert Tuning(p).values["gap_s"] == {}


def test_a_tuned_call_is_held_back_and_a_flag_never(tmp_path):
    now = [0.0]
    t = Tuning(None, now=lambda: now[0])
    t.put({"gap_s": {"gap": 60}, "same_s": {"lap": 300}, "shelf_s": {"lap": 6}}, save=False)
    assert t.stops("gap", "Gap one.") == ""
    t.heard("gap", "Gap one.")
    t.heard("flag", "Yellow.")
    now[0] = 30
    assert t.stops("gap", "Something else.") == "gap_s" and t.stops("flag", "Yellow.") == ""
    now[0] = 61
    assert t.stops("gap", "Gap one.") == ""
    t.heard("lap", "Last lap one thirty.")
    assert t.stops("lap", "Last lap one forty.") == "same_s" and t.stops("lap", "New best.") == ""
    assert t.expires("lap", 25.0) == 6 and t.expires("gap", 25.0) == 25.0


@pytest.mark.parametrize("change", [
    {"type": "tune", "knob": "gap_s", "kind": "flag", "value": 60}, {"type": "tune", "knob": "gap_s", "kind": "gap", "value": 5000},
    {"type": "tune", "knob": ["gap_s"], "kind": "gap", "value": 5}, {"type": "tune", "knob": "gap_s", "kind": ["gap"], "value": 5},
    {"type": "run", "cmd": "x"}, {"type": "note", "text": "Be brief."}, "gap", {"type": "code", "task": "x"}])
def test_a_proposal_that_is_not_allowed_changes_nothing(tmp_path, change):
    si, clock, said, _ = make(tmp_path, {**TUNE, "change": change})
    drive(si, clock)
    assert si.st["exp"] is None and not said and si.tuning.values["gap_s"] == {} and "did not work" in si.error


def test_a_number_that_cannot_come_down_is_refused():
    assert S.parse(json.dumps({**TUNE, "metric": "late.gap"}), {"late.gap": 0}, True) is None
    assert S.parse("Sorry, no.", {}, True) is None


# ---- trying and judging ----------------------------------------------------------------------------------------------------

def test_a_change_is_told_tried_and_kept_when_it_helped(tmp_path):
    si, clock, said, c = make(tmp_path)
    drive(si, clock)
    assert si.st["exp"]["state"] == "trying" and si.tuning.values["gap_s"] == {"gap": 120} and said[-1][0] == TUNE["say"]
    assert si.st["exp"]["label"] == "gap calls at least 120 seconds apart"
    assert "Gap behind" in c.prompts[0] and "Made-up" not in c.prompts[0]
    drive(si, clock, gaps_a_lap=1, laps=7, kind="qualifying")                  # another kind of session says nothing about it
    drive(si, clock, laps=3)                                                    # too short
    assert si.st["exp"]["trials"] == []
    c.reply = {"found": "fine", "change": None}
    drive(si, clock, gaps_a_lap=0, asked=())
    assert si.st["exp"] is not None                                             # one short race is not enough
    clock.t += 600
    p = session(si.folder / "diary", clock, gaps_a_lap=0)
    si.st["exp"]["base"]["calls"] = 2                                           # rare already: silence is not a fault
    si.session_over(p, wait=True)
    assert si.st["exp"] is None and si.st["history"][0]["result"] == "kept" and si.tuning.values["gap_s"] == {"gap": 120}
    assert Tuning(tmp_path / "tuning.json").values["gap_s"] == {"gap": 120}      # also after a restart


def test_a_change_that_did_not_help_is_taken_back(tmp_path):
    si, clock, said, c = make(tmp_path)
    drive(si, clock)
    c.reply = {"found": "fine", "change": None}
    drive(si, clock)
    drive(si, clock)
    assert si.tuning.values["gap_s"] == {} and si.st["history"][0]["result"] == "taken back"
    assert "going back" in said[-1][0] and "repeats." not in said[-1][0]


def test_going_silent_or_being_asked_for_is_not_an_improvement():
    base = {"value": 10, "laps": 10, "calls": 10, "asked": 0}
    e = lambda **t: {"metric": "repeats.gap", "kind": "gap", "base": base, "trials": [{"value": 0, "laps": 10, "calls": 4, "asked": 0, **t}]}
    assert S.judge(e())[0] and not S.judge(e(calls=0))[0] and not S.judge(e(asked=3))[0]
    assert "from 10 to 0" in S.judge(e())[1]


def test_only_one_thing_at_a_time_and_a_daily_limit(tmp_path):
    si, clock, said, c = make(tmp_path)
    drive(si, clock)
    drive(si, clock, laps=6)
    assert len(c.prompts) == 1
    c.reply = {"found": "fine", "change": None}
    si.undo()
    for _ in range(10):
        drive(si, clock, laps=6)
    assert len(c.prompts) <= S.REVIEWS_A_DAY + 1                                # (the made-up day may roll over once)


def test_off_track_only(tmp_path):
    si, clock, said, c = make(tmp_path)
    si.idle = lambda: False
    threading.Thread(target=si.session_over, args=(session(si.folder / "diary", clock), True), daemon=True).start()
    time.sleep(0.3)
    assert not c.prompts
    si.on = lambda: False                                                       # turned off while waiting: it never happens
    time.sleep(2.3)
    assert not c.prompts and si.st["done"] == []


def test_told_again_only_when_it_was_not_heard(tmp_path):
    si, clock, said, _ = make(tmp_path)
    drive(si, clock)
    si.driving_again()
    assert len(said) == 2
    said[-1][1]()                                                                # heard
    si.driving_again()
    assert len(said) == 2


def test_turning_it_off_takes_back_what_was_only_tried(tmp_path):
    si, clock, _, _ = make(tmp_path)
    drive(si, clock)
    si.turned_off()
    assert si.tuning.values["gap_s"] == {} and si.st["exp"] is None


def test_reset_puts_kept_values_back(tmp_path):
    si, clock, _, _ = make(tmp_path)
    drive(si, clock)
    si.keep()
    assert si.tuning.values["gap_s"] and "back to normal" in si.reset() and si.tuning.values["gap_s"] == {}


# ---- changes of the code -------------------------------------------------------------------------------------------------------

def test_a_code_change_is_built_tried_and_reverted(tmp_path):
    b = Builder()
    si, clock, said, c = make(tmp_path, CODE, b)
    drive(si, clock)
    row = b.rows[0]
    assert row["want"] == "Say the gap in fewer words." and si.st["exp"]["state"] == "building"
    si.built({**row, "result": "live", "sha": "abc"})
    assert si.st["exp"]["state"] == "trying"
    assert si.undo() and b.rows[1]["undo"] == "abc" and si.st["exp"]["state"] == "undoing"
    si.built({**b.rows[1], "result": "taken out"})
    assert si.st["exp"] is None and si.st["history"][-1]["result"] == "taken back"
    c.reply = CODE
    drive(si, clock)                                                              # another one the same day: builds have no daily limit
    assert len(b.rows) == 3 and "not possible now" not in c.prompts[-1] and si.st["exp"]["state"] == "building"


def test_a_build_that_failed_or_was_lost_frees_the_mode(tmp_path):
    b = Builder()
    si, clock, said, _ = make(tmp_path, CODE, b)
    drive(si, clock)
    si.built({**b.rows[0], "result": "built but its checks failed, not applied"})
    assert si.st["exp"] is None and si.st["history"][-1]["result"] == "not built"
    si, clock, said, _ = make(tmp_path / "2", CODE, b)
    drive(si, clock)
    si.check_build()
    assert si.st["exp"] is None
    si, clock, said, _ = make(tmp_path / "3", CODE, b)
    drive(si, clock)
    si.turned_off()
    assert si.st["exp"] is None and b.gone


def test_files_it_may_never_change():
    for p in ("StintRadio/stintradio/selfimprove.py", "StintRadio/stintradio/tuning.py", "StintRadio/stintradio/config.py", "StintRadio/stintradio/livecapture_tab.py",
              "StintRadio/stintradio/wishes.py", "StintRadio/stintradio/pitmenu.py", "StintRadio/tests/test_selfimprove.py", "StintRadio/tests/conftest.py",
              "dev-plugin/scripts/kdev.py", "DriverDirector/driverdirector/obs.py", ".claude/settings.json", "StintRadio/.claude/x.json",
              "StintRadio/pyproject.toml", "StintRadio/packaging/build.py", "README.md"):
        assert W.PROTECTED.search(p), p
    for p in ("StintRadio/stintradio/racewatch.py", "StintRadio/stintradio/phrases.py", "StintRadio/tests/test_new.py", "dev-plugin/backlog.md",
              "StintRadio/docs/USER_GUIDE.md"):
        assert not W.PROTECTED.search(p), p


def git(cwd, *a):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.strip()


def repo(tmp_path, changes):
    """A real repository with a finished round on a branch."""
    r = tmp_path / "repo"
    (r / "StintRadio" / "stintradio").mkdir(parents=True)
    for f in ("racewatch.py", "tuning.py"):
        (r / "StintRadio" / "stintradio" / f).write_text("a = 1\n", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main", str(r))
    git(r, "config", "user.name", "t")
    git(r, "config", "user.email", "t@example.com")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "start")
    git(r, "switch", "-qc", "improve/r1")
    for f, text in changes.items():
        p = r / "StintRadio" / "stintradio" / f
        p.unlink() if text is None else p.write_text(text, encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "round")
    git(r, "switch", "-q", "main")
    return r


def builder(tmp_path, r, tests_ok=True, idle=lambda: True):
    ended = []

    def run(cmd, cwd, timeout=900):
        if cmd[0] == "git":
            return W._run(cmd, cwd, timeout)
        if "loop" in cmd:
            rep = tmp_path / "ROUND_REPORT.md"
            rep.write_text("Verdict: all checks passed.", encoding="utf-8")
            return 0, f"## Round 1: r1\nreport: {rep}\n"
        return (0, "") if tests_ok else (1, "1 failed")
    said = []
    w = W.Wishes(said.append, None, run=run, folder=tmp_path, repo=r, start_thread=False, idle=idle, on_self=lambda x: ended.append(dict(x)))
    return w, ended, said


def test_a_code_change_goes_in_and_comes_out_again(tmp_path, monkeypatch):
    monkeypatch.setattr(W.time, "sleep", lambda s: None)
    r = repo(tmp_path, {"racewatch.py": "a = 2\n"})
    f = r / "StintRadio" / "stintradio" / "racewatch.py"
    w, ended, said = builder(tmp_path, r)
    w.add_self(id="e1", want="x", label="x")
    w._work()
    assert ended[-1]["result"] == "live" and f.read_text() == "a = 2\n" and not (tmp_path / W.ANNOUNCE).exists()
    w.add_self(id="e1", want="x", undo=ended[-1]["sha"])
    w._work()
    assert ended[-1]["result"] == "taken out" and f.read_text() == "a = 1\n"
    n = git(r, "rev-list", "--count", "HEAD")
    w.add_self(id="e1", want="x", undo=ended[0]["sha"])                         # asked twice (a restart in between): once is enough
    w._work()
    assert git(r, "rev-list", "--count", "HEAD") == n


@pytest.mark.parametrize("changes", [{"tuning.py": "a = 9\n"}, {"racewatch.py": None}])
def test_a_build_that_touches_what_it_may_not_is_refused(tmp_path, changes):
    r = repo(tmp_path, changes)
    head = git(r, "rev-parse", "HEAD")
    w, ended, said = builder(tmp_path, r)
    w.add_self(id="e1", want="x", label="x")
    w._work()
    assert ended[-1]["result"].startswith("refused") and git(r, "rev-parse", "HEAD") == head and not said


def test_its_builds_wait_until_nobody_drives_but_the_drivers_do_not(tmp_path):
    w, ended, said = builder(tmp_path, tmp_path, idle=lambda: False)
    w.add_self(id="e1", want="own idea", label="x")
    assert w._next() is None and w.busy()
    w.request("something the driver asked for")
    assert w._next()["want"].startswith("something the driver") and [q["want"] for q in w.queue] == ["own idea"]


def test_work_stops_when_driving_begins(tmp_path):
    t0, pids = time.monotonic(), []
    with pytest.raises(W.Cut):
        W._run_until([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, 90, lambda: time.monotonic() - t0 > 1.0, pids.append)
    assert time.monotonic() - t0 < 20 and pids
    rc, out = W._run_until([sys.executable, "-c", "print('hello')"], tmp_path, 60, lambda: False)
    assert rc == 0 and "hello" in out


def test_a_build_that_is_cut_off_three_times_is_given_up(tmp_path):
    w, ended, _ = builder(tmp_path, tmp_path)
    w.run = lambda *a, **k: (0, "")
    row = {"want": "x", "id": "e", "by": "self", "result": "waiting", "started": 1.0}
    for n in range(3):
        row["round"] = f"r{n}"
        w._later(row)
    assert len(w.queue) == 2 and "driving began" in ended[-1]["result"]


# ---- by radio, in the engineer and in the panel -------------------------------------------------------------------------------------

def test_the_words_it_understands(tmp_path):
    si, clock, _, _ = make(tmp_path)
    turned = []
    svc = NS(improver=si, set_self_improve=turned.append)
    assert "is on" in S.answer(svc, "Turn on self-improvement mode") and "is off" in S.answer(svc, "Bono, switch off self improvement please") and turned == [True, False]
    assert S.answer(svc, "That was better") is None and S.answer(svc, "go back") is None         # nothing is being tried
    drive(si, clock)
    assert "trying this" in S.answer(svc, "What are you trying?")
    for q in ("was my last lap better", "that lap was better", "should I go back to the pits", "how far back is he", "keep it above thirty"):
        assert S.answer(svc, q) is None, q
    assert "keep it" in S.answer(svc, "Yeah, that's much better") and si.st["history"][-1]["result"] == "kept"
    si.st["history"].clear()
    si.tuning.put({})
    drive(si, clock)
    assert "old way" in S.answer(svc, "Bono, go back to how it was") and si.st["history"][-1]["result"] == "taken back"


def live(tmp_path, **kw):
    svc = LiveService(str(tmp_path), LiveSettings(self_improve=True, **kw))
    svc.clips = []
    svc.radio = NS(submit=lambda text, cb, failed=None, **k: cb(tmp_path / "x.wav"))
    svc.speaker = NS(epoch=0, interrupt=lambda: None, speaking=False, say_file=lambda *a, heard=None: svc.clips.append((a, heard)))
    return svc


def test_the_engineer_writes_the_diary_and_follows_the_tuning(tmp_path, monkeypatch):
    from stintradio import voice
    monkeypatch.setattr(voice, "master", lambda p, d: p)
    svc = live(tmp_path)
    svc._improver()
    svc.sample, svc.status = NS(track="t", car="c", speed=200, brake=0), "driving"
    svc.snap = {"session": 10, "cars": [{"name": "Sam Hartley", "me": False}, {"name": "Me Too", "me": True}]}
    svc._improve_tick()
    assert svc.diary.path is not None and not svc.idle()
    svc.tuning.put({"gap_s": {"gap": 100}, "shelf_s": {"gap": 5}})
    svc._radio(Msg("Hartley is one point five behind.", kind="gap"))
    (args, heard), = svc.clips
    assert args[2] == 5 and heard is not None
    heard()
    svc._radio(Msg("Hartley is one point two behind.", kind="gap"))
    assert len(svc.clips) == 1                                                    # held back
    svc._radio(Msg("Yellow flag.", kind="flag"))
    assert len(svc.clips) == 2
    over = []
    svc.improver.session_over = over.append
    svc.sample, svc.status = None, "waiting"
    svc._improve_tick()
    assert not over                                                               # a pause menu is not the end
    svc._drove_at -= S.IDLE_S + 1
    svc._improve_tick()
    text = over[0].read_text(encoding="utf-8")
    assert "Hartley" not in text and '"muted"' in text and '"heard"' in text and '"kind": "race"' in text


def test_off_writes_nothing_and_a_replay_has_no_improver(tmp_path):
    svc = live(tmp_path)
    svc.cfg.self_improve = False
    svc._improver()
    svc.sample, svc.status = NS(track="t", car="c"), "driving"
    svc._improve_tick()
    assert svc.diary.path is None
    svc = LiveService(str(tmp_path), LiveSettings(self_improve=True, game="replay"))
    assert svc._improver() is None


def test_the_switch_is_kept_and_off_by_default(tmp_path):
    from stintradio.config import Settings
    assert LiveSettings().self_improve is False
    svc = live(tmp_path)
    svc.set_self_improve(True)
    assert Settings.load().live.self_improve is True
    svc.set_self_improve(False)
    assert Settings.load().live.self_improve is False


def test_a_learned_style_reaches_the_answers(tmp_path):
    svc = NS(tuning=Tuning(None))
    assert ask.style_notes(svc) == "" and ask.style_notes(NS()) == ""
    svc.tuning.put({"notes": ["At most ten words."]}, save=False)
    assert "At most ten words." in ask.style_notes(svc)


def test_the_web_address_and_the_panel(tmp_path):
    from fastapi.testclient import TestClient
    from stintradio.config import Settings
    from stintradio.server import create_app
    c = TestClient(create_app(Settings()))
    assert c.get("/api/improve").json()["on"] is False
    assert c.post("/api/improve", json={"do": "on"}).json()["on"] is True and Settings.load().live.self_improve is True
    assert c.post("/api/improve", json={"do": "delete everything"}).status_code == 400
    assert c.post("/api/improve", json={"do": "undo"}).status_code == 400                    # the engineer is not running
    si, clock, _, _ = make(tmp_path)
    drive(si, clock)
    v = si.view()
    assert "trying something" in improve_tab.state_line(v)[0] and TUNE["found"] in improve_tab.report(v)
    si.undo()
    assert "TAKEN BACK" in improve_tab.report(si.view()) and "nothing is being tried" in improve_tab.state_line(si.view())[0]
    assert improve_tab.state_line(None)[0].startswith("Start StintRadio") and improve_tab.state_line({"on": False})[0] == "Off"
