"""A new setup file after practice or qualifying: data per lap, Claude's proposal checked, a new file written."""
import json
from types import SimpleNamespace

from stintradio import ask
from stintradio import setuplab as SL

SVM = """VehicleClassSetting="Ferrari_296_LMGT3 GT3 WEC2025"
UpgradeSetting=(1078172,0,0,0)

[GENERAL]
Notes="race setup"
Symmetric=1
FuelSetting=87//0.88
VirtualEnergySetting=60//60% (about 17 laps)

[REARWING]
RWSetting=6//4.50 deg

[SUSPENSION]
FrontAntiSwaySetting=3//P3
RearAntiSwaySetting=2//P2
FrontToeOffsetSetting=0//N/A

[CONTROLS]
RearBrakeSetting=22//51.5:48.5

[FRONTLEFT]
CamberSetting=26//-2.0 deg
PressureSetting=0//19.7 psi

[FRONTRIGHT]
CamberSetting=26//-2.0 deg
PressureSetting=0//19.7 psi
"""


def snap(session, lap, in_pits=False):
    return {"session": session, "lap": lap, "fuel": 80.0 - lap * 2.5, "me": {"in_pits": in_pits},
            "car": {"tyre_lcr": [[80, 75, 70], [70, 75, 80], [72, 74, 76], [76, 74, 72]],
                    "press_kpa": [170, 171, 168, 169], "brake_c": [450, 455, 380, 385], "ve": 0.9 - lap * 0.03}}


def run(lab, session, laps, t0=0.0):
    t = t0
    ev = None
    for lap in laps:
        for _ in range(25):
            ev = lab.add(snap(session, lap), 150.0, t, "Imola", "Ferrari 296 LMGT3 Evo") or ev
            t += 1.0
    return ev, t


def test_lab_collects_practice_laps_and_ends_with_the_session():
    lab = SL.SetupLab()
    run(lab, 2, [1, 2, 3, 4])
    assert lab.ready()
    s = lab.summary()
    assert s["laps"] == 3 and s["tyre_lcr_c"][0] == [80, 75, 70]
    assert s["fuel_per_lap"] == 2.5 and s["ve_per_lap_pct"] == 3.0
    assert "front left: tread inside 70 C, middle 75 C, outside 80 C" in SL.describe(s)
    ev, _ = run(lab, 10, [1])                      # the race starts: the practice run is over
    assert ev == "finished" and lab._ended[3] == "practice"


def test_race_laps_are_not_collected():
    lab = SL.SetupLab()
    run(lab, 11, [1, 2, 3, 4])
    assert not lab.ready()


def test_back_in_the_garage_finishes_the_run():
    lab = SL.SetupLab()
    _, t = run(lab, 6, [1, 2, 3, 4])
    assert not lab.idle_finished(t + 10)
    assert lab.idle_finished(t + SL.IDLE_S + 1)


def test_check_keeps_only_allowed_changes_and_mirrors():
    params = SL.parse_svm(SVM)
    prop = {"changes": [
        {"section": "suspension", "key": "FrontAntiSwaySetting", "to": 2, "why": "less understeer"},
        {"section": "FRONTLEFT", "key": "CamberSetting", "to": 27, "why": "inside too hot"},
        {"section": "GENERAL", "key": "VirtualEnergySetting", "to": 61},          # never changed here
        {"section": "SUSPENSION", "key": "FrontToeOffsetSetting", "to": 1},       # N/A
        {"section": "CONTROLS", "key": "RearBrakeSetting", "to": 30},             # too far
        {"section": "REARWING", "key": "RWSetting", "to": 6}]}                    # no change
    ch = SL.check(prop, params, symmetric=True)
    assert [(c["section"], c["key"], c["from"], c["to"]) for c in ch] == [
        ("SUSPENSION", "FrontAntiSwaySetting", 3, 2), ("FRONTLEFT", "CamberSetting", 26, 27),
        ("FRONTRIGHT", "CamberSetting", 26, 27)]


def test_make_writes_a_new_file_and_leaves_the_old(tmp_path):
    folder = tmp_path / "Settings" / "Imola"
    folder.mkdir(parents=True)
    src = folder / "GT3_296_Imola_Race.svm"
    src.write_text(SVM, encoding="utf-8")
    reply = json.dumps({"changes": [{"section": "SUSPENSION", "key": "FrontAntiSwaySetting", "to": 2, "why": "x"}],
                        "say": "Front bar one click softer for the understeer."})
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: SimpleNamespace(
        content=[SimpleNamespace(type="text", text=reply)])))
    assert SL.find_setup(tmp_path / "Settings", "Ferrari 296 LMGT3 Evo") == src
    lab = SL.SetupLab()
    run(lab, 2, [1, 2, 3, 4])
    r = SL.make(lab.summary(), src, client, "practice", "Ferrari 296 LMGT3 Evo", "Imola")
    assert src.read_text(encoding="utf-8") == SVM
    new = r["file"].read_text(encoding="utf-8")
    assert r["file"].name == "GT3_296_Imola_Race-SR1.svm"
    assert "FrontAntiSwaySetting=2//StintRadio: was 3 (P3)" in new
    assert 'Notes="StintRadio ' in new and "FrontAntiSwaySetting 3->2" in new
    assert "Front bar one click softer" in r["say"] and "GT3_296_Imola_Race-SR1" in r["say"]
    assert SL.find_setup(tmp_path / "Settings", "Ferrari 296 LMGT3 Evo") == src      # our own files are not a base


def test_no_changes_says_keep_it(tmp_path):
    src = tmp_path / "a.svm"
    src.write_text(SVM, encoding="utf-8")
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: SimpleNamespace(
        content=[SimpleNamespace(type="text", text='{"changes": [], "say": ""}')])))
    r = SL.make({"laps": 3, "tyre_lcr_c": [[1, 1, 1]] * 4, "press_kpa": [1] * 4, "brake_max_c": [1] * 4}, src, client,
                "qualify", "car", "track")
    assert r["file"] is None and "keep the setup" in r["say"]


def test_radio_asks_for_a_setup(tmp_path):
    assert SL.wants_setup("can you update my setup")
    assert SL.wants_setup("make me a new setup for the race")
    assert not SL.wants_setup("how much fuel do I have")
    clip = tmp_path / "q" / "ask.wav"
    clip.parent.mkdir()
    clip.write_bytes(b"RIFF")
    svc = SimpleNamespace(setup_now=lambda: "", engineer=None, cfg=None, qa=[])
    a = ask.handle(clip, svc, "key", client=None, post=lambda url, h, body: b'{"text": "Update my setup please."}')
    assert a.command == "setup"
    assert SL.session_kind(3) == "practice" and SL.session_kind(6) == "qualify" and SL.session_kind(11) == "race"
