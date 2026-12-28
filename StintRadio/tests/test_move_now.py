from stintradio.livecapture_tab import move_now_note


def test_move_now_needs_a_folder_to_move_to():
    assert move_now_note("") == "Choose a folder under 'When finished, move to' first."
    assert move_now_note("   ") == "Choose a folder under 'When finished, move to' first."


def test_move_now_can_start_when_a_folder_is_set():
    assert move_now_note("D:/Videos/KerbApex") == ""
