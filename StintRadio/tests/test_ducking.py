"""The game is turned down while the engineer speaks and put back after."""
import time

from stintradio import ducking


class Vol:
    def __init__(self, v): self.v = v
    def GetMasterVolume(self): return self.v
    def SetMasterVolume(self, v, ctx): self.v = v


def test_game_goes_down_while_speaking_and_comes_back(tmp_path, monkeypatch):
    monkeypatch.setattr(ducking, "RELEASE_AFTER", 0.15)
    game = Vol(0.8)
    d = ducking.Ducker(6.0, tmp_path / "s.json", sessions=lambda: [game])
    d.hold()
    assert game.v < 0.8 * 0.55 and (tmp_path / "s.json").exists()
    d.release()
    assert game.v < 0.8                              # a short gap does not bring it back at once
    time.sleep(0.5)
    assert game.v == 0.8 and not (tmp_path / "s.json").exists()


def test_a_crash_while_ducked_is_mended_at_the_next_start(tmp_path):
    (tmp_path / "s.json").write_text('{"volume": 0.7}')
    game = Vol(0.2)
    ducking.Ducker(6.0, tmp_path / "s.json", sessions=lambda: [game])
    assert game.v == 0.7


def test_zero_db_never_touches_the_game(tmp_path):
    game = Vol(1.0)
    d = ducking.Ducker(0, tmp_path / "s.json", sessions=lambda: [game])
    d.hold(); d.release()
    assert game.v == 1.0


def test_speaker_holds_and_releases_around_each_clip(tmp_path):
    from stintradio import voice
    calls = []

    class D:
        def hold(self): calls.append("hold")
        def release(self): calls.append("release")
    (tmp_path / "x.wav").write_bytes(b"")
    sp = voice.Speaker(tmp_path, play=lambda p: calls.append("play"), ducker=D())
    sp.say("x")
    time.sleep(0.4)
    assert calls == ["hold", "play", "release"]
