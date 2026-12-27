from driverdirector import madden as m


def rows_from(spec):
    """spec: list of (seconds, kind) with kind live | menu | close | still."""
    vals = {"live": (0.7, 70, 15.0), "menu": (0.0, 25, 10.0), "close": (0.1, 110, 40.0), "still": (0.7, 70, 1.0)}
    rows, t = [], 0.0
    for secs, kind in spec:
        for _ in range(int(secs * m.FPS)):
            rows.append([t, *vals[kind]])
            t += 1 / m.FPS
    return rows


def test_turf_is_the_olive_field_not_red_or_white():
    assert m.is_turf(59, 66, 34) and m.is_turf(76, 93, 48)
    assert not m.is_turf(93, 43, 36)          # 49ers red
    assert m.is_turf(149, 150, 128)           # sunlit field
    assert not m.is_turf(230, 230, 228)       # white jersey


def test_menus_and_closeups_are_cut_and_padding_stops_at_a_menu():
    segs = m.segments(rows_from([(10, "menu"), (20, "live"), (5, "close"), (10, "menu"), (15, "live"), (8, "menu")]))
    assert len(segs) == 2
    (a1, b1), (a2, b2) = segs
    assert 9.5 <= a1 <= 10.0 and 30.0 <= b1 <= 31.0         # 0.5 s either side, into the close-up only
    assert a2 >= 45.0 and b2 <= 60.0                         # never into the menus around it


def test_short_flashes_of_field_are_dropped():
    assert m.segments(rows_from([(10, "menu"), (3, "live"), (10, "menu")])) == []


def test_long_still_wait_at_the_line_is_shortened():
    segs = m.segments(rows_from([(5, "menu"), (10, "live"), (12, "still"), (10, "live"), (5, "menu")]))
    kept = sum(b - a for a, b in segs)
    assert len(segs) == 2 and 21 <= kept <= 23               # 32 s of field, about 10.5 s of the wait gone


def test_a_new_opponent_on_the_score_bug_starts_a_new_game():
    gb, sf, det = (86, 95, 88), (151, 47, 48), (39, 111, 154)
    samples = [(t * 5.0, gb, sf) for t in range(10)] + [(t * 5.0, gb, det) for t in range(14, 30)]
    spans = m.games("x.mp4", samples)
    assert len(spans) == 2 and spans[0][1] == (45.0 + 70.0) / 2
    assert m.split([(10.0, 40.0), (50.0, 70.0), (80.0, 100.0)], spans) == [[(10.0, 40.0), (50.0, 57.5)],
                                                                           [(57.5, 70.0), (80.0, 100.0)]]


def test_one_odd_sample_does_not_start_a_game():
    gb, sf, det = (86, 95, 88), (151, 47, 48), (39, 111, 154)
    samples = [(t * 5.0, gb, sf) for t in range(10)] + [(50.0, gb, det)] + [(t * 5.0, gb, sf) for t in range(11, 20)]
    assert len(m.games("x.mp4", samples)) == 1


def test_title_and_draft_use_the_recording_date():
    v = r"D:\x\Madden NFL 27 2026-12-18 19-08-53.mp4"
    assert m.title_lines(v, "Packers at 49ers") == ["Madden NFL 27", "Packers at 49ers", "18 December 2026"]


def test_pieces_fade_their_sound_at_each_cut_and_only_the_ends_fade_to_black(monkeypatch):
    monkeypatch.setattr(m.compose, "ffmpeg_bin", lambda: "ffmpeg")
    mid = " ".join(m.piece_command("v.mp4", 10.0, 20.0, "o.mp4"))
    assert "-ss 10.000 -t 10.000" in mid and "afade=t=in:d=0.04" in mid and "afade=t=out:st=9.960:d=0.04" in mid
    assert "fade=t=in:st=0" not in mid.replace("afade", "")
    first = " ".join(m.piece_command("v.mp4", 0.0, 12.0, "o.mp4", first=True, title=["Madden NFL 27"]))
    last = " ".join(m.piece_command("v.mp4", 0.0, 12.0, "o.mp4", last=True))
    assert ",fade=t=in:st=0:d=1.00" in first and ",fade=t=out:st=10.500" in last
