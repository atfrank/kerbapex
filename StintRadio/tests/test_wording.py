"""The lively engineer: varied lines that keep their facts, moods, takes of the countdown words, shorter countdowns, places."""
import re
from types import SimpleNamespace as NS

import pytest

from stintradio import radio as R
from stintradio import voice as V
from stintradio.engineer import Engineer, Msg
from stintradio.racewatch import RaceWatch
from stintradio.service import LiveService
from stintradio.wording import LINES, Wording, mood

CALLS = ["Local yellow ahead, careful.", "Turn twelve.", "Five minutes to go.", "Lap time one thirty-nine four.", "Up to P5.",
         "P11, Robin three tenths ahead, closing, Casey five point nine behind.", "Go ahead, Alex.",
         "Fuel's good to the flag, about two laps in hand."]


@pytest.mark.parametrize("call", CALLS)
def test_every_way_is_used_before_one_comes_back_and_facts_stay(call):
    w, n = Wording(1), 1 + next(len(more) for p, more in LINES if p.fullmatch(call))
    said = [w.vary(call) for _ in range(3 * n)]
    assert all(len(set(said[k:k + n])) == n for k in (0, n, 2 * n)) and all(a != b for a, b in zip(said, said[1:]))
    facts = re.findall(r"P\d+|twelve|five|one thirty-nine four|robin|three tenths|casey|point nine|closing|alex|two laps", call, re.I)
    for s in said:
        assert "{" not in s and s[0].isupper() and all(f.lower() in s.lower() for f in facts), s


def test_names_keep_their_capital_and_unknown_lines_stay():
    w = Wording(2)
    assert all("Casey" in w.vary(CALLS[5]) for _ in range(8)) and w.vary("Box now.") == "Box now."


def test_mood():
    assert mood("flag", "Yellow.") == "up" and mood("lap", "Fastest lap!") == "up" and mood("fuel", "Fuel's good.") == ""


def test_service_varies_and_marks_the_mood():
    svc = LiveService("")
    said = []
    svc.speaker, svc.engineer = NS(epoch=0), Engineer(driver="Alex")
    svc.radio = NS(submit=lambda text, cb, failed=None, mood="": said.append((text, mood)))
    svc._radio(Msg("Local yellow ahead, careful.", kind="flag"))
    assert said == [("Local yellow ahead, careful.", "")]                 # without wording: as before
    svc.wording = Wording(3)
    for _ in range(5):
        svc._radio(Msg("Local yellow ahead, careful.", kind="flag"))
    assert len({t for t, _ in said[1:]}) == 5 and {m for _, m in said[1:]} == {"up"}


def test_moods_have_their_own_clips_and_style(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "data_dir", lambda: tmp_path)
    v = R.KokoroVoice("bm_george", 1.0)
    r = R.Radio("kokoro", None, chatterbox=v)
    assert r.path_for("Hi.") != r.path_for("Hi.", "up")
    jobs = []
    monkeypatch.setattr(R.ChatterboxVoice, "speak", lambda self, text, out, ex=0.5: jobs.append(self._job(text, ex)))
    for kw in ({}, {"mood": "up"}, {"take": 2}):
        v.speak("Hi.", tmp_path / "x.wav", **kw)
    assert [j["voice"] for j in jobs] == ["bm_george", "bm_george+am_fenrir:0.35", "bm_george"]          # a countdown word: his own voice
    assert jobs[1]["speed"] > jobs[0]["speed"] == 1.0


def test_countdown_words_do_not_repeat_the_same_take(tmp_path):
    for n in ("n1", "n1~1", "n1~2", "n2", "n10"):
        (tmp_path / f"{n}.wav").write_bytes(b"")
    sp = V.Speaker(tmp_path, play=lambda p: None)
    got = [sp._take("n1").stem for _ in range(30)]
    assert set(got) == {"n1", "n1~1", "n1~2"} and all(a != b for a, b in zip(got, got[1:])) and sp._take("n2").stem == "n2"


def test_countdowns_get_shorter_once_a_corner_is_known():
    c, early, late = NS(n=1, brake=500.0, apex=600.0, gear=3), set(), set()
    for seed in range(12):
        cues = V.BrakeCues(4, False, variety=True, seed=seed)
        for lap in range(10):
            out = []
            for d in range(0, 1000, 5):
                out += cues.due(float(d), 180.0, 1000.0, [c])
            assert out[-1] == "brake"
            (early if lap < 4 else late).add(out[0])
    assert "brake_in_4" in early and late == {"brake_in_3", "brake_in_2", "brake"}


def test_places_are_called_once_settled():
    w, out = RaceWatch(), []
    def at(t, place, laps=3, pits=False):
        w._place({"t": t, "phase": 5}, {"place": place, "in_pits": pits, "laps": laps, "finish": 0}, out)
    at(0, 9, laps=0); at(1, 7, laps=0); at(2, 7)                           # the first lap's shuffle is not called
    at(10, 6); at(12, 7); at(13, 6); at(15, 6)
    assert out == []                                                      # side by side
    at(17.5, 6)
    assert [m.text for m in out] == ["Up to P6."]
    at(40, 8); at(45, 8)
    assert out[-1].text == "Down to P8."
    at(70, 12, pits=True); at(80, 12); at(90, 12)
    assert len(out) == 2
