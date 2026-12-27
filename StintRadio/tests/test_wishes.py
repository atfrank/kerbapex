"""Features asked for on the radio: built in a sandbox round, merged only when every check passes, then a restart."""
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from stintradio import ask, wishes as W


class FakeRun:
    """Answers the commands the builder runs: the kdev round, git and pytest."""

    def __init__(self, tmp_path, checks_pass=True, merge_ok=True, tests_ok=True, commits=True):
        self.tmp, self.calls = tmp_path, []
        self.checks_pass, self.merge_ok, self.tests_ok, self.commits = checks_pass, merge_ok, tests_ok, commits

    def __call__(self, cmd, cwd, timeout=900):
        self.calls.append(cmd)
        if "loop" in cmd:
            rep = self.tmp / "ROUND_REPORT.md"
            rep.write_text("Verdict: " + ("all checks passed" if self.checks_pass else "CHECKS FAILED") + ".", encoding="utf-8")
            return 0, f"## Round 1: 20261205-1200-auto1\n...\nreport: {rep}\n"
        if cmd[:2] == ["git", "log"]:
            return 0, "abc123 Warn when a car closes in\n" if self.commits else ""
        if cmd[:2] == ["git", "merge"]:
            return (0, "") if self.merge_ok or "--abort" in cmd else (1, "CONFLICT")
        if cmd[:2] == ["git", "revert"]:
            return 0, ""
        if "pytest" in cmd:
            return (0, "ok") if self.tests_ok else (1, "1 failed")
        return 0, ""


def make(tmp_path, **kw):
    said, quits = [], []
    run = FakeRun(tmp_path, **kw)
    w = W.Wishes(said.append, lambda: quits.append(1), run=run, folder=tmp_path, start_thread=False)
    return w, run, said, quits


def test_passing_build_is_merged_and_restarts(tmp_path, monkeypatch):
    monkeypatch.setattr(W.time, "sleep", lambda s: None)
    relaunched = []
    monkeypatch.setattr(W, "relaunch", lambda: relaunched.append(1))
    w, run, said, quits = make(tmp_path)
    assert w.request("warn me when a car behind closes by half a second a lap") == ""
    w._work()
    merges = [c for c in run.calls if c[:2] == ["git", "merge"]]
    assert merges == [["git", "merge", "--no-ff", "--no-edit", "improve/20261205-1200-auto1"]]
    assert relaunched and quits
    assert "New feature ready" in said[-1]
    news = json.loads((tmp_path / W.ANNOUNCE).read_text(encoding="utf-8"))
    assert news["want"].startswith("warn me")


def test_failed_checks_change_nothing(tmp_path):
    w, run, said, quits = make(tmp_path, checks_pass=False)
    w.request("show tyre temperatures")
    w._work()
    assert not any(c[:2] == ["git", "merge"] for c in run.calls) and not quits
    assert "failed its checks" in said[-1]
    assert "not applied" in w.status()


def test_merge_clash_is_aborted(tmp_path):
    w, run, said, quits = make(tmp_path, merge_ok=False)
    w.request("show tyre temperatures")
    w._work()
    assert ["git", "merge", "--abort"] in run.calls and not quits


def test_tests_failing_here_revert_the_merge(tmp_path):
    w, run, said, quits = make(tmp_path, tests_ok=False)
    w.request("show tyre temperatures")
    w._work()
    assert ["git", "revert", "-m", "1", "--no-edit", "HEAD"] in run.calls and not quits
    assert "took it out again" in said[-1]


def test_queue_and_duplicates(tmp_path):
    w, run, said, quits = make(tmp_path)
    w.current = {"want": "a", "started": 0.0}
    assert "queued" in w.request("b")
    assert "already" in w.request("B")
    assert "Waiting to be built: b" in w.status()


def test_resume_announces_and_requeues(tmp_path):
    (tmp_path / W.ANNOUNCE).write_text(json.dumps({"want": "fuel alarm", "queue": ["tyre temps"]}), encoding="utf-8")
    w, run, said, quits = make(tmp_path)
    assert w.resume() == "The radio's back. New: fuel alarm."
    assert [q["want"] for q in w.queue] == ["tyre temps"]
    assert w.resume() is None


def test_answer_carries_a_build_request():
    reply = ('{"reply": "Can\'t do that yet, having it built.", "job": null, "remember": null, "forget": null, '
             '"build": "warn me when a car behind is closing fast"}')
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: SimpleNamespace(
        content=[SimpleNamespace(type="text", text=reply)])))
    a = ask.answer("can you warn me when someone is catching me fast?", "Lap 3.", client)
    assert a.build == "warn me when a car behind is closing fast"
    assert "build" in ask.SYSTEM


def test_greeting_is_answered_without_claude():
    assert ask.greeting_reply("Hi Bono.", "Alex") == "Loud and clear, Alex."          # Bono is the engineer
    assert ask.greeting_reply("radio check", "") == "Loud and clear."
    assert ask.greeting_reply("Hi, how much fuel do I have left for the rest of the race?", "Bono") is None


def test_engineer_knows_its_own_name_and_the_drivers():
    from stintradio.config import LiveSettings
    from stintradio.engineer import Engineer
    from stintradio.service import LiveService
    svc = LiveService("")
    svc.cfg, svc.engineer = LiveSettings(driver_name="Alex", engineer_name="Bono"), Engineer(driver="Alex")
    f = ask.facts(svc)
    assert "the engineer's, is Bono" in f and "The driver's name is Alex." in f


# ---- clashes, with real git repositories --------------------------------------------------------------------------------

def _git(cwd, *a):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def _repo(tmp_path):
    """A checkout with app.py, and a finished build that changed its last line."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.com")
    (repo / "app.py").write_text("one\ntwo\n", encoding="utf-8")
    (repo / "other.py").write_text("x\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "start")
    _git(repo, "worktree", "add", "-q", str(tmp_path / "round"), "-b", "improve/r1")
    (tmp_path / "round" / "app.py").write_text("one\ntwo\nfeature\n", encoding="utf-8")
    _git(tmp_path / "round", "commit", "-qam", "feature")
    return repo


def _wishes(tmp_path, repo, update=None):
    said, updates = [], []

    def run(cmd, cwd, timeout=900):
        if cmd[0] == "git":
            return W._run(cmd, cwd, timeout)
        if "update" in cmd:
            updates.append(cmd)
            return update() if update else (1, "no")
        return 0, "ok"
    (tmp_path / "builds").mkdir(exist_ok=True)
    return W.Wishes(said.append, run=run, folder=tmp_path, repo=repo, start_thread=False), said, updates


def test_a_build_waits_for_files_that_are_being_edited(tmp_path):
    repo = _repo(tmp_path)
    (repo / "app.py").write_text("one, half edited\ntwo\n", encoding="utf-8")
    w, said, _ = _wishes(tmp_path, repo)
    b = {"want": "a feature", "branch": "improve/r1", "started": 0.0, "result": ""}
    assert not w.land(b) and b["result"] == W.READY and "being edited" in said[-1]
    assert not w.land(b) and len(said) == 1                                           # said once
    assert (repo / "app.py").read_text(encoding="utf-8").startswith("one, half edited")
    w.ready.append(b)
    w._save()
    again, said, _ = _wishes(tmp_path, repo)                                          # StintRadio restarted
    assert again.resume() is None and [r["branch"] for r in again.ready] == ["improve/r1"]
    assert again._next() is None and "ready, waiting" in again.status()
    _git(repo, "checkout", "--", "app.py")                                            # the edit is gone
    b = again._next()
    assert b["branch"] == "improve/r1" and again.land(b) and b["result"] == "live"
    assert "feature" in (repo / "app.py").read_text(encoding="utf-8")


def test_edits_in_other_files_do_not_hold_a_build_up(tmp_path):
    repo = _repo(tmp_path)
    (repo / "other.py").write_text("edited\n", encoding="utf-8")
    w, _, updates = _wishes(tmp_path, repo)
    b = {"want": "a feature", "branch": "improve/r1", "started": 0.0, "result": ""}
    assert w.land(b) and not updates
    assert (repo / "other.py").read_text(encoding="utf-8") == "edited\n"


def test_overlapping_code_is_brought_up_to_date_and_merged(tmp_path):
    repo, tree = _repo(tmp_path), tmp_path / "round"
    (repo / "app.py").write_text("one\ntwo\nanother feature\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "another")

    def update():                                                                     # what kdev.py round update does
        subprocess.run(["git", "merge", "main"], cwd=tree, capture_output=True)
        (tree / "app.py").write_text("one\ntwo\nanother feature\nfeature\n", encoding="utf-8")
        _git(tree, "commit", "-qam", "both")
        rep = tmp_path / "ROUND_REPORT.md"
        rep.write_text("Verdict: all checks passed.", encoding="utf-8")
        return 0, f"report: {rep}\n"
    w, _, updates = _wishes(tmp_path, repo, update)
    b = {"want": "a feature", "branch": "improve/r1", "started": 0.0, "result": ""}
    assert w.land(b) and len(updates) == 1
    assert (repo / "app.py").read_text(encoding="utf-8") == "one\ntwo\nanother feature\nfeature\n"


def test_an_overlap_that_cannot_be_settled_changes_nothing(tmp_path):
    repo = _repo(tmp_path)
    (repo / "app.py").write_text("one\ntwo\nanother feature\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "another")
    head = _git(repo, "rev-parse", "HEAD")
    w, said, _ = _wishes(tmp_path, repo)
    b = {"want": "a feature", "branch": "improve/r1", "started": 0.0, "result": ""}
    assert not w.land(b) and "clashes" in said[-1]
    assert _git(repo, "rev-parse", "HEAD") == head and not _git(repo, "status", "--porcelain").strip()


# ---- a restart in the middle of a build -----------------------------------------------------------------------------------

HOLD = """
import sys, time
sys.path.insert(0, sys.argv[1])
import kdev
with kdev.working("r1"):
    print("started", flush=True)
    time.sleep(float(sys.argv[2]))
    kdev.say("nobody reads this " * 2000)                       # the StintRadio that asked for it has gone
    (kdev.ROUNDS / "r1").mkdir(exist_ok=True)
    (kdev.ROUNDS / "r1" / "ROUND_REPORT.md").write_text("Verdict: all checks passed.", encoding="utf-8")
"""


def _other_process(seconds):
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(W.KDEV.parent), str(seconds)], stdout=subprocess.PIPE, text=True,
                         creationflags=W.NO_WINDOW)
    assert p.stdout.readline().strip() == "started"
    p.stdout.close()                                                                  # like a pipe whose reader ended
    return p


def _interrupted(tmp_path, monkeypatch, repo):
    """What the last StintRadio left behind: a build in hand and one waiting."""
    monkeypatch.setenv("KERBAPEX_ROUNDS", str(tmp_path / "rounds"))
    now = time.time()
    rows = [{"want": "old", "asked": now - 9e5, "started": 0.0, "result": "waiting"},
            {"want": "done", "asked": now, "started": now, "result": "live"},
            {"want": "queued", "asked": now, "started": 0.0, "result": "waiting"},
            {"want": "a feature", "asked": now, "started": now, "result": "waiting", "round": "r1"}]
    (tmp_path / "builds.json").write_text(json.dumps(rows), encoding="utf-8")
    w, said, _ = _wishes(tmp_path, repo)
    assert w.resume() is None and [q["want"] for q in w.queue] == ["a feature", "queued"]
    assert w.resume() is None and len(w.queue) == 2                                   # the coach stopped and started: once only
    return w, said


@pytest.mark.skipif(sys.platform != "win32", reason="an open file can be deleted elsewhere")
def test_a_build_that_outlives_the_app_is_waited_for_and_merged(tmp_path, monkeypatch):
    repo, sleep = _repo(tmp_path), time.sleep
    w, _ = _interrupted(tmp_path, monkeypatch, repo)
    p, waits = _other_process(1.0), []
    monkeypatch.setattr(W.time, "sleep", lambda s: (waits.append(s), sleep(0.1)))
    b = w._next()
    assert w.pick_up(b) and waits and b["result"] == "live" and p.wait(10) == 0
    assert "feature" in (repo / "app.py").read_text(encoding="utf-8")
    again = dict(b, result="waiting")
    assert not w.pick_up(again) and again["result"] == "live"                         # merged already: no second restart


@pytest.mark.skipif(sys.platform != "win32", reason="an open file can be deleted elsewhere")
def test_a_build_that_died_is_built_again_once(tmp_path, monkeypatch):
    w, said = _interrupted(tmp_path, monkeypatch, _repo(tmp_path))
    p = _other_process(60)
    assert W.still_going("r1")
    p.kill()
    p.wait(10)
    end = time.time() + 10
    while W.still_going("r1") and time.time() < end:                                  # the venv's launcher ends its python with it
        time.sleep(0.1)
    assert not W.still_going("r1")
    built = []
    w.build = lambda b: built.append(b["want"]) or False
    b = w._next()
    w.pick_up(b)
    assert built == ["a feature"]
    w.pick_up(b)
    assert built == ["a feature"] and "cut off" in said[-1]


def test_the_round_is_written_down_before_it_is_built(tmp_path):
    w, run, said, quits = make(tmp_path, checks_pass=False)
    seen = []
    inner = w.run
    w.run = lambda cmd, cwd, timeout=900: (seen.append(json.loads((tmp_path / "builds.json").read_text(encoding="utf-8")))
                                           if "loop" in cmd else None, inner(cmd, cwd, timeout))[1]
    w.request("fuel alarm")
    w._work()
    loop = next(c for c in run.calls if "loop" in c)
    assert seen[0][0]["round"] == loop[loop.index("--id") + 1]
