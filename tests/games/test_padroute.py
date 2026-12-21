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


def test_touch_pointer_follows_the_browser():
    from faction.games.padroute import wants_touch_pointer
    assert wants_touch_pointer("builtin:browser", False)
    assert not wants_touch_pointer("builtin:browser", True)     # a menu over it navigates by arrows
    assert not wants_touch_pointer("builtin:youtube", False)
    assert not wants_touch_pointer(None, False)
    sent = []
    r = PadRouter(lambda m: None, sent.append)
    for front, overlay in [(None, False), (None, False), ("builtin:browser", False),
                           ("builtin:browser", False), ("builtin:browser", True), (None, False)]:
        r.update_touch(front, overlay)
    assert sent == [False, True, False]
    r.resync()
    r.update_touch(None, False)
    assert sent == [False, True, False, False]
