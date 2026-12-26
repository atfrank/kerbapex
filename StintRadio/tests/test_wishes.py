"""Features asked for on the radio: built in a sandbox round, merged only when every check passes, then a restart."""
import json
from types import SimpleNamespace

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
