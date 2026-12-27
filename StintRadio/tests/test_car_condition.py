"""The engineer's CAR CONDITION facts: damage, tyres, brakes and energy from LMU's own readings."""
from stintradio import ask

LIVE = {"tyre_c": [53.6, 55.0, 55.3, 55.2], "press_kpa": [155.2, 155.8, 158.2, 158.5],
        "brake_c": [472.6, 474.0, 457.2, 458.0], "flat": [False] * 4, "wheel_off": [False] * 4, "dents": [0] * 8,
        "overheating": False, "parts_off": False, "rear_tyre": "Medium", "ve": 0.5056, "battery": 0.0}


def test_clean_car():
    f = ask.car_condition(LIVE, "Medium")
    assert "No damage." in f
    assert "Tyre compound Medium." in f
    assert "front left 54 degrees C" in f and "22.5 psi" in f
    assert "Brake temperatures: front left 473 degrees C" in f
    assert "Virtual energy left: 51 percent." in f
    assert "battery" not in f                      # no hybrid: nothing said


def test_damage_and_puncture():
    car = dict(LIVE, dents=[0, 2, 1, 0, 0, 0, 0, 0], flat=[False, True, False, False], parts_off=True, overheating=True)
    f = ask.car_condition(car, "Medium")
    assert "bodywork damaged at 2 of 8 places around the car, 1 of them heavy" in f
    assert "parts have come off the car" in f and "puncture on the front right" in f and "overheating" in f


def test_mixed_compounds_and_nothing():
    assert "Medium on the front, Soft on the rear" in ask.car_condition(dict(LIVE, rear_tyre="Soft"), "Medium")
    assert ask.car_condition(None) == "" and ask.car_condition({}) == ""


def test_facts_include_the_block():
    assert "CAR CONDITION" in ask.SYSTEM
