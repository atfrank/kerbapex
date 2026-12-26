"""Quick answers: push-to-talk that stops by itself, plain questions without Claude, answers begun with their first sentence."""
import io
import time
from types import SimpleNamespace as NS

import pytest

from stintradio import ask, ptt
from stintradio import voice as V
from stintradio.racewatch import RaceWatch
from stintradio.service import LiveService


def _ends(levels):
    t = ptt.Talk()
    return next((round((i + 1) * t.FRAME_S, 2) for i, x in enumerate(levels) if t.feed(x)), None)


@pytest.mark.parametrize("noise", [-90, -62, -45])
def test_stops_after_the_question_not_in_a_breath(noise):
    quiet, talk = [noise] * 20, [-25, -28, -22, -30, -26] * 10
    end = _ends(quiet + talk + [noise] * 15 + talk + [noise] * 60)              # 0.45 s of breath in between
    assert 0.6 + 1.5 + 0.45 + 1.5 + 0.8 < end < 5.2
    assert _ends(talk + [noise] * 60) is not None                               # talking from the first moment


def test_does_not_stop_before_anything_was_said():
    assert _ends([-60] * 300) is None
    assert _ends(([-60] * 20 + [-20]) * 15) is None                             # clicks of the paddles


def test_loudness():
    assert ptt.loudness(b"\x00\x00" * 480) == -90.0 and ptt.loudness(b"\x00\x40" * 480) == pytest.approx(-6.02, abs=0.01)


def _press(presses, auto=True, finish_at=1.0):
    now, log = [0.0], []
    rec = NS(finished=False, start=lambda: log.append(("start", now[0])), stop=lambda: log.append(("stop", now[0])))
    class B:
        def down(self):
            now[0] += 0.05
            rec.finished = bool(log) and log[-1][0] == "start" and now[0] - log[-1][1] > finish_at
            p.stop_flag = now[0] > 8
            return any(t <= now[0] < t + 0.1 for t in presses)
    p = ptt.PushToTalk(B(), rec, None, poll=0, clock=lambda: now[0], mode="toggle", max_s=5, auto_stop=auto)
    p.run()
    return log


def test_one_press_is_enough_and_a_late_second_press_does_not_ask_again():
    log = _press([1.0, 2.6])
    assert [w for w, _ in log] == ["start", "stop"] and log[1][1] < 2.3
    assert [w for w, _ in _press([1.0, 4.5])] == ["start", "stop"] * 2           # a new question later
    assert _press([1.0], auto=False)[1][1] > 5.9                                 # switched off: the limit


SNAP = {"session": 10, "fuel": 30.0, "max_laps": 20, "end_t": 0, "t": 100.0, "track_len": 1000.0, "me": {"laps": 5, "dist": 0.0, "place": 4}}


def _svc(**kw):
    return NS(**{"snap": SNAP, "watch": RaceWatch(_use=[2.0, 2.0]), "gaps": (None, 1.2, 0.8), "qa": [], **kw})


def test_plain_questions_need_no_claude(tmp_path):
    def asks(q, svc=None):
        f = tmp_path / "d" / "ask.wav"
        f.parent.mkdir(exist_ok=True)
        f.write_bytes(b"x")
        return ask.handle(f, svc or _svc(), "k", None, post=lambda *a: ('{"text": "%s"}' % q).encode()).reply
    assert asks("Hey Bono, how much fuel do I have left? [engine noise]") == "Fuel is thirty litres, fifteen laps in the tank, about fifteen to go."
    assert asks("Hey Bono, um, what position am I in?").startswith("P4, gap ahead one point two")
    assert asks("How many laps left?") == "About fifteen laps to go."
    assert asks("Hey, Bono, can you hear me? [keyboard clacking]") in [g.format(n="") for g in ask.GREET_REPLIES]


def test_anything_more_goes_to_claude():
    for q in ("How much fuel should I add at the stop?", "What was the gap last lap?", "Where am I losing time?", "Is my fuel enough for the race?"):
        assert ask.quick_answer(_svc(), q) is None
    assert ask.quick_answer(_svc(snap=None), "How much fuel?") is None
    assert ask.quick_answer(_svc(snap={**SNAP, "fuel": -1}), "How much fuel?") is None
    assert ask.quick_answer(_svc(snap={**SNAP, "session": 1}), "How many laps left?") is None


def test_an_answer_is_begun_with_its_first_sentence(monkeypatch):
    monkeypatch.setattr(V, "master", lambda p, d: p)
    svc, said, made = LiveService(""), [], []
    svc.speaker = NS(epoch=0, say_file=lambda p, *a: said.append(p))
    svc.radio = NS(engine="kokoro", make=lambda t: made.append((t, len(said))) or t)
    svc._say_answer("You lost a tenth in turn five. Brake at one point five hundred. Then push!")
    for _ in range(100):
        if len(said) == 3:
            break
        time.sleep(0.01)
    assert said == ["You lost a tenth in turn five.", "Brake at one point five hundred.", "Then push!"]
    assert [n for _, n in made] == [0, 1, 2]                                     # each queued before the next is made
    svc.speaker.epoch, said[:] = 0, []
    svc.radio.make = lambda t: setattr(svc.speaker, "epoch", 1) or t             # the driver cuts in
    svc._say_answer("One. Two.")
    time.sleep(0.05)
    assert said == []


def test_recorder_notices_the_end(tmp_path):
    r = ptt.Recorder("ffmpeg", "mic")
    frame = lambda v: v.to_bytes(2, "little") * 480
    r.proc = NS(stdout=io.BytesIO(frame(3) * 20 + frame(3000) * 40 + frame(3) * 40))
    r._follow(r.proc)
    assert r.finished


def test_only_a_greeting_is_answered_as_one():
    for q in ("Hi Bono.", "Hey, Bono, can you hear me?", "Hello!", "Radio check, please.", "Bono, are you there?", "Good morning, Bono."):
        assert ask.greeting_reply(q), q
    for q in ("Hey, Bono, do I have damage?", "Hey Bono, box this lap?", "Hi, who is ahead?", "Hey Bono, any rain coming?", "Morning rain?  Is it coming?"):
        assert ask.greeting_reply(q) is None, q
