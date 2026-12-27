from faction.games.padroute import PadRouter, wanted, wants_touch_pointer


def test_wanted():
    assert wanted(None, False) == "dpad"
    assert wanted("steam:620", False) == "gamepad"      # game showing: the pad goes to it, ungrabbed
    assert wanted("steam:620", True) == "dpad"          # menu over the game takes the pad back
    assert wanted(None, True) == "dpad"
    assert wanted("builtin:waydroid", False) == "android"   # Android: pads through, Back = Android Back
    assert wanted("builtin:waydroid", True) == "dpad"
    assert wanted("builtin:waydroid", False, android_app=True) == "android_app"   # app from its own tile
    assert wanted("builtin:waydroid", True, android_app=True) == "dpad"


def test_router_sends_only_changes():
    sent = []
    r = PadRouter(sent.append)
    r.update(None, False)                       # first update always sends (inputd state unknown)
    r.update(None, False)
    r.update("steam:620", False)
    r.update("steam:620", False)
    r.update("steam:620", True)
    r.update(None, False)
    assert sent == ["dpad", "gamepad", "dpad"]


def test_browser_uses_directional_input_and_pluto_keeps_touch_pointer():
    from faction.games.padroute import wants_touch_pointer
    assert wanted("builtin:browser", False) == "browser"
    assert not wants_touch_pointer("builtin:browser", False)
    assert wants_touch_pointer("builtin:pluto-web", False)
    assert not wants_touch_pointer("builtin:browser", True)     # a menu over it navigates by arrows
    assert not wants_touch_pointer("builtin:youtube", False)
    assert not wants_touch_pointer(None, False)
    sent = []
    r = PadRouter(lambda m: None, sent.append)
    for front, overlay in [(None, False), (None, False), ("builtin:pluto-web", False),
                           ("builtin:pluto-web", False), ("builtin:pluto-web", True), (None, False)]:
        r.update_touch(front, overlay)
    assert sent == [False, True, False]
    r.resync()
    r.update_touch(None, False)
    assert sent == [False, True, False, False]


def test_paramount_is_driven_like_the_browser():
    # Chrome may run without the TV overlay: Menu toggles the pointer and the Siri touch
    # surface is a trackpad, so the remote can click on the Paramount+ page.
    assert wanted("builtin:paramount", False) == "browser"
    assert wants_touch_pointer("builtin:paramount", False)
    assert wanted("builtin:paramount", True) == "dpad"
    assert not wants_touch_pointer("builtin:paramount", True)
