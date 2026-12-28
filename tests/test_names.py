from beachmark3d import names


def test_a_failure_does_not_repeat_a_name_written_with_underscores():
    said = names.of_failure("rear_axle_r", "rear_axle_r cracks from fatigue")
    assert said == "Rear axle r cracks from fatigue"


def test_a_failure_says_each_word_once():
    assert names.of_failure("rod", "rod cracks from fatigue") == "Rod cracks from fatigue"
    assert names.of_failure("crank_pin", "pin bends") == "Crank pin bends"
    assert names.of_failure("crank_pin", "bearing surface overheats") == "Crank pin overheats"
    assert names.of_failure("bush", "bush wears past its limit") == "Bush wears past its limit"
    screw = names.of_failure("lead_screw", "screw is driven back by the load")
    assert screw == "Lead screw is driven back by the load"
    assert names.of_failure("planet_pin[2]", "pin bends") == "Planet pin 3 bends"
    assert names.of_failure("drive", "motor stalls", "drive.stall") == "Motor stalls"


def test_an_input_is_called_what_the_setup_calls_it():
    assert names.of_input("rod.eye_width") == "Rod, width across the pin hole boss"
    assert names.of_input("joint.crank_pin.length") == "Crank pin, length"
    assert names.of_input("PLA on PLA.wear_rate") == "PLA on PLA, wear rate"
    assert names.of_input("load.press force") == "Press force"
    assert names.of_input("duty.ambient") == "Room temperature"
