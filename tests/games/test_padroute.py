from faction.games.padroute import PadRouter, wanted


def test_wanted():
    assert wanted(False, False) == "dpad"
    assert wanted(True, False) == "gamepad"      # game showing: the pad goes to it, ungrabbed
    assert wanted(True, True) == "dpad"          # menu over the game takes the pad back
    assert wanted(False, True) == "dpad"


def test_router_sends_only_changes():
    sent = []
    r = PadRouter(sent.append)
    r.update(False, False)                       # first update always sends (inputd state unknown)
    r.update(False, False)
    r.update(True, False)
    r.update(True, False)
    r.update(True, True)
    r.update(False, False)
    assert sent == ["dpad", "gamepad", "dpad"]
