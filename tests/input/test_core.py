import json

from faction.input.core import InputCore
from faction.input.emitter import RecordingEmitter, char_to_key
from faction.input.events import Ev
import input_fakes as fakes


class FakeHandle:
    def __init__(self):
        self.grabbed = False

    def grab(self):
        self.grabbed = True

    def ungrab(self):
        self.grabbed = False


def mk(store):
    sigs = []
    em = RecordingEmitter()
    core = InputCore(em, store, signal=lambda *a: sigs.append(a), clock=lambda: 0.0)
    return core, em, sigs


def feed(core, dev, evs, t=0.0):
    for e in evs:
        core.handle(dev.id, e, t)


def test_usable_signals_and_list(store):
    core, em, sigs = mk(store)
    core.announce(force=True)
    assert sigs[-1] == ("NoInputDevices",)
    core.add_device(fakes.macbook_kbd())           # broken internal keyboard: still nothing usable
    assert ("InputDeviceAvailable",) not in sigs
    pad = core.add_device(fakes.xbox(), FakeHandle())
    assert sigs[-1] == ("InputDeviceAvailable",)
    devs = json.loads([s for s in sigs if s[0] == "DevicesChanged"][-1][1])
    assert {d["kind"] for d in devs} == {"keyboard", "gamepad"}
    core.remove_device(pad.id)
    assert sigs[-1] == ("NoInputDevices",)


def test_gamepad_emits_keys_and_passthrough_releases_grab(store):
    core, em, sigs = mk(store)
    h = FakeHandle()
    pad = core.add_device(fakes.xbox(), h)
    assert h.grabbed
    feed(core, pad, fakes.key("BTN_SOUTH", 1))
    assert em.log[-1] == ("key", "KEY_ENTER", 1)
    assert ("Action", "select", pad.id) in sigs and ("Button", "a", pad.id) in sigs
    core.set_mode("gamepad")
    assert ("key", "KEY_ENTER", 0) in em.log         # held key released on switch
    assert not h.grabbed
    em.log.clear()
    feed(core, pad, fakes.key("BTN_SOUTH", 1))
    assert em.log == []                              # game reads the pad directly
    feed(core, pad, fakes.key("BTN_MODE", 1))
    feed(core, pad, fakes.key("BTN_MODE", 0))
    assert em.log == [("key", "KEY_HOMEPAGE", 1), ("key", "KEY_HOMEPAGE", 0)]   # Guide still brings TV home
    core.set_mode("dpad")
    assert h.grabbed


def test_keyboard_never_reemitted(store):
    core, em, sigs = mk(store)
    h = FakeHandle()
    kb = core.add_device(fakes.usb_kbd(), h)
    feed(core, kb, fakes.key("KEY_UP", 1))
    assert em.log == [] and not h.grabbed
    assert ("Action", "up", kb.id) in sigs


def test_learn_mode_programs_any_remote(store):
    core, em, sigs = mk(store)
    ir = core.add_device(fakes.rc_ir(), FakeHandle())
    assert core.start_learn("play_pause", "")
    feed(core, ir, [Ev("EV_MSC", "MSC_SCAN", 0x1E3B), Ev("EV_SYN", "SYN_REPORT", 0)])
    assert sigs[-1] == ("Learned", "play_pause", ir.id, "scan:0x1e3b")
    assert core.learning is None and em.log == []
    feed(core, ir, [Ev("EV_MSC", "MSC_SCAN", 0x1E3B), Ev("EV_SYN", "SYN_REPORT", 0)])
    assert em.keys_pressed() == ["KEY_PLAYPAUSE"]
    # learn a key on the onn remote, then reset it
    onn = core.add_device(fakes.onn(), FakeHandle())
    core.start_learn("menu", onn.id)
    feed(core, onn, fakes.key("KEY_POWER", 1))
    feed(core, onn, fakes.key("KEY_POWER", 0))      # release of the learned press emits nothing
    assert sigs[-1][0] == "Learned" and "KEY_POWER" not in str(em.log)
    em.log.clear()
    feed(core, onn, fakes.key("KEY_POWER", 1))
    assert em.keys_pressed() == ["KEY_COMPOSE"]
    core.reset_device(onn.id)
    em.log.clear()
    feed(core, onn, fakes.key("KEY_POWER", 1))
    assert em.keys_pressed() == ["KEY_POWER"]


def test_learn_validation_and_timeout(store):
    core, em, sigs = mk(store)
    assert not core.start_learn("nonsense", "")
    assert not core.start_learn("up", "missing-device")
    assert core.start_learn("up", "")
    core.poll(100.0)
    assert core.learning is None


def test_injection(store):
    core, em, sigs = mk(store)
    assert core.inject_action("back")
    assert em.log == [("key", "KEY_ESC", 1), ("key", "KEY_ESC", 0)]
    em.log.clear()
    assert core.inject_text("Hi!") == 0
    assert em.log[0] == ("key", "KEY_LEFTSHIFT", 1) and ("key", "KEY_H", 1) in em.log
    assert core.inject_text("é") == 1
    assert core.inject_key("BackSpace")
    core.inject_pointer(5, -3)
    assert em.log[-1] == ("rel", 5, -3, 0, 0)
    assert char_to_key("?") == ("KEY_SLASH", True)
    assert core.inject_action("launch:org.jellyfin")
    assert sigs[-1] == ("Action", "launch:org.jellyfin", "api")


def test_hold_through_core_poll(store):
    t = [0.0]
    em = RecordingEmitter()
    core = InputCore(em, store, clock=lambda: t[0])
    ir = core.add_device(fakes.apple_ir(), FakeHandle())
    core.handle(ir.id, Ev("EV_KEY", "KEY_MENU", 1))
    assert core.poll() == 0.7
    t[0] = 0.8
    core.poll()
    assert em.keys_pressed() == ["KEY_HOMEPAGE"]


def test_phone_control_chars_and_keys(store):
    core, em, sigs = mk(store)
    core.inject_text("\b\n\t\x1b\x7f")
    assert em.keys_pressed() == ["KEY_BACKSPACE", "KEY_ENTER", "KEY_TAB", "KEY_ESC", "KEY_DELETE"]
    em.log.clear()
    for k in ("BackSpace", "Enter", "Tab", "Escape", "Delete", "Left", "Right", "Up", "Down",
              "Home", "End", "PageUp", "PageDown", "space"):
        assert core.inject_key(k), k
    core.inject_click("middle")
    assert em.log[-1] == ("key", "BTN_MIDDLE", 0)
    core.inject_scroll(0, -2)
    assert em.log[-1] == ("rel", 0, 0, -2, 0)


def test_mode_switcher_on_onn_input_button(store):
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    feed(core, onn, fakes.key("KEY_TV", 1))
    feed(core, onn, fakes.key("KEY_TV", 0))
    assert ("Action", "mode_switch", onn.id) in sigs
    assert em.log == []                      # signal only: no stray key reaches Steam/desktop


def test_guide_hold_opens_mode_switcher_tap_is_home(store):
    t = [0.0]
    sigs = []
    em = RecordingEmitter()
    core = InputCore(em, store, signal=lambda *a: sigs.append(a), clock=lambda: t[0])
    pad = core.add_device(fakes.xbox(), FakeHandle())
    core.handle(pad.id, Ev("EV_KEY", "BTN_MODE", 1))
    t[0] = 0.8
    core.poll()
    core.handle(pad.id, Ev("EV_KEY", "BTN_MODE", 0))
    assert ("Action", "mode_switch", pad.id) in sigs
    assert not any(s == ("Action", "home", pad.id) for s in sigs)
    core.handle(pad.id, Ev("EV_KEY", "BTN_MODE", 1))
    core.handle(pad.id, Ev("EV_KEY", "BTN_MODE", 0))
    assert ("Action", "home", pad.id) in sigs


def test_remap_any_button_to_any_system_action(store):
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    for act in ("switch:steam", "switch:desktop", "switch:tv", "mode_switch", "quick_menu",
                "launch:org.jellyfin", "mute"):
        assert core.start_learn(act, onn.id), act
        feed(core, onn, fakes.key("KEY_MUTE", 1))
        feed(core, onn, fakes.key("KEY_MUTE", 0))
        assert sigs[-1] == ("Learned", act, onn.id, "KEY_MUTE")
    assert not core.start_learn("launch:", onn.id) and not core.start_learn("bogus", onn.id)
    feed(core, onn, fakes.key("KEY_MUTE", 1))
    # a learned system action never leaks a key
    core.start_learn("switch:steam", onn.id)
    feed(core, onn, fakes.key("KEY_MUTE", 1)); feed(core, onn, fakes.key("KEY_MUTE", 0))
    em.log.clear()
    feed(core, onn, fakes.key("KEY_MUTE", 1)); feed(core, onn, fakes.key("KEY_MUTE", 0))
    assert em.log == [] and ("Action", "switch:steam", onn.id) in sigs
    # unbinding
    core.start_learn("none", onn.id)
    feed(core, onn, fakes.key("KEY_MUTE", 1)); feed(core, onn, fakes.key("KEY_MUTE", 0))
    em.log.clear()
    feed(core, onn, fakes.key("KEY_MUTE", 1))
    assert em.log == []
    assert core.bindings(onn.id)["learned"]["keys"]["KEY_MUTE"] is None


def test_unbound_button_raises_signal_and_catalog(store):
    from faction.input.core import action_catalog
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    feed(core, onn, fakes.key("KEY_PROG3", 1))
    assert ("Unbound", onn.id, "KEY_PROG3") in sigs
    names = {a["action"] for a in action_catalog()}
    assert {"mode_switch", "switch:steam", "switch:desktop", "switch:tv", "select", "mute", "none"} <= names


def test_input_button_on_text_console_returns_to_tv(store):
    """On tty2.. the shell isn't visible: Input/quick menu send console_return, not mode_switch."""
    sigs = []
    on_tty = [True]
    core = InputCore(RecordingEmitter(), store, signal=lambda *a: sigs.append(a), clock=lambda: 0.0,
                     on_text_vt=lambda: on_tty[0])
    onn = core.add_device(fakes.onn(), FakeHandle())
    feed(core, onn, fakes.key("KEY_TV", 1) + fakes.key("KEY_TV", 0))
    acts = [s[1] for s in sigs if s[0] == "Action"]
    assert acts == ["console_return"]
    on_tty[0] = False                                   # back on the TV: the switcher again
    feed(core, onn, fakes.key("KEY_TV", 1) + fakes.key("KEY_TV", 0))
    assert [s[1] for s in sigs if s[0] == "Action"][-1] == "mode_switch"


def test_text_vt_check_failure_keeps_mode_switch(store):
    sigs = []
    core = InputCore(RecordingEmitter(), store, signal=lambda *a: sigs.append(a), clock=lambda: 0.0,
                     on_text_vt=lambda: 1 / 0)
    onn = core.add_device(fakes.onn(), FakeHandle())
    feed(core, onn, fakes.key("KEY_TV", 1) + fakes.key("KEY_TV", 0))
    assert ("Action", "mode_switch", onn.id) in sigs


def _clocked(store):
    t = [0.0]
    sigs = []
    em = RecordingEmitter()
    core = InputCore(em, store, signal=lambda *a: sigs.append(a), clock=lambda: t[0])
    return core, em, sigs, t


def test_learn_hold_binds_long_press_only(store):
    core, em, sigs, t = _clocked(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    assert core.start_learn("quick_menu", onn.id)
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 1))
    t[0] = 1.0
    core.poll()                                     # held long enough: learned as a hold
    assert sigs[-1] == ("Learned", "quick_menu", onn.id, "hold:KEY_PROG1")
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 0))
    assert em.log == []
    sigs.clear()
    # tap: nothing (the button has no tap binding), and no "program this button?" offer either
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 1))
    t[0] = 1.2
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 0))
    assert em.log == [] and not [s for s in sigs if s[0] in ("Action", "Unbound")]
    # hold: quick menu
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 1))
    t[0] = 2.2
    core.poll()
    assert ("Action", "quick_menu", onn.id) in sigs
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 0))
    bnd = core.bindings(onn.id)
    assert bnd["learned"]["hold"]["KEY_PROG1"] == {"ms": 700, "action": "quick_menu"}


def test_learn_hold_keeps_the_tap_binding(store):
    core, em, sigs, t = _clocked(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    core.start_learn("mute", onn.id)
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 1))
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 0))     # quick tap
    assert sigs[-1] == ("Learned", "mute", onn.id, "KEY_PROG2")
    core.start_learn("power", onn.id)
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 1))
    t[0] = 0.9
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 0))     # released after the hold time
    assert sigs[-1] == ("Learned", "power", onn.id, "hold:KEY_PROG2")
    em.log.clear()
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 1))
    t[0] = 1.0
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 0))
    assert em.keys_pressed() == ["KEY_MUTE"]              # tap still mutes
    em.log.clear()
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 1))
    t[0] = 2.0
    core.poll()
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG2", 0))
    assert em.keys_pressed() == ["KEY_POWER"]


def test_sweep_skip_with_a_button_already_set(store):
    core, em, sigs, t = _clocked(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    core.start_learn("up", onn.id)
    feed(core, onn, fakes.key("KEY_PROG1", 1) + fakes.key("KEY_PROG1", 0), 0.0)
    assert core.start_learn("down", onn.id, ["KEY_PROG1"])
    feed(core, onn, fakes.key("KEY_PROG1", 1) + fakes.key("KEY_PROG1", 0), 0.0)
    assert sigs[-1] == ("LearnSkipped", "down", onn.id, "KEY_PROG1")
    assert core.bindings(onn.id)["learned"]["keys"]["KEY_PROG1"] == "up"
    # holding a button set earlier still binds its long press
    core.start_learn("quick_menu", onn.id, ["KEY_PROG1"])
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 1))
    t[0] = 5.0
    core.poll()
    assert sigs[-1] == ("Learned", "quick_menu", onn.id, "hold:KEY_PROG1")


def test_learn_hold_unbind_with_none(store):
    core, em, sigs, t = _clocked(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    core.start_learn("quick_menu", onn.id)
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 1)); t[0] = 1.0; core.poll()
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 0))
    core.start_learn("none", onn.id)
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 1)); t[0] = 2.0; core.poll()
    core.handle(onn.id, Ev("EV_KEY", "KEY_PROG1", 0))
    assert "KEY_PROG1" not in (core.bindings(onn.id)["hold"] or {})


def test_touch_pointer_reaches_touch_devices_only(store):
    from faction.input import siri
    core, em, sigs = mk(store)
    s = core.add_device(siri.device_info("aa:bb:cc:dd:ee:ff"))
    o = core.add_device(fakes.onn())
    core.set_touch_pointer(True)
    assert s.mapper.touch_pointer and core.touch_pointer
    late = core.add_device(fakes.xbox())
    assert late.mapper.touch_pointer                # devices that connect later follow the flag
    assert core.mode == "dpad"                      # the global mode is untouched
    core.set_touch_pointer(False)
    assert not s.mapper.touch_pointer and not o.mapper.touch_pointer


def test_browser_controller_operates_native_pointer(store):
    core, emitter, _ = mk(store)
    core.set_mode("browser")
    core.inject_action("back")
    assert emitter.keys_pressed() == ["KEY_BACK"]
    core.inject_action("menu")
    core.inject_action("right")
    core.inject_action("select")
    core.inject_action("search")
    assert ("rel", 5, 0, 0, 0) in emitter.log
    assert emitter.keys_pressed()[-2:] == ["BTN_LEFT", "KEY_F11"]
    core.inject_action("back")
    core.inject_action("right")
    assert emitter.keys_pressed()[-1] == "KEY_RIGHT"


def test_stuck_button_is_released_when_its_release_never_comes(store):
    from faction.input.core import STUCK_S
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    feed(core, onn, fakes.key("KEY_DOWN", 1), 0.0)
    assert em.log[-1] == ("key", "KEY_DOWN", 1)
    core.poll(STUCK_S - 1)
    assert em.log[-1] == ("key", "KEY_DOWN", 1)            # still within a plausible hold
    deadline = core.poll(STUCK_S + 1)
    assert em.log[-1] == ("key", "KEY_DOWN", 0)            # let go: other remotes work again
    assert onn.held == {}
    assert deadline is None or deadline > STUCK_S + 1
    # a fresh press goes through
    feed(core, onn, fakes.key("KEY_DOWN", 1), STUCK_S + 2)
    assert em.log[-1] == ("key", "KEY_DOWN", 1)


def test_key_repeats_keep_a_real_hold_alive(store):
    from faction.input.core import STUCK_S
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    feed(core, onn, fakes.key("KEY_DOWN", 1), 0.0)
    for t in range(1, 60):                                  # kernel autorepeat while held
        feed(core, onn, fakes.key("KEY_DOWN", 2), float(t))
        core.poll(float(t))
    assert em.log.count(("key", "KEY_DOWN", 0)) == 0
    feed(core, onn, fakes.key("KEY_DOWN", 0), 60.0)
    assert em.log[-1] == ("key", "KEY_DOWN", 0)
    assert onn.held == {}


def test_stuck_deadline_wakes_the_timer_loop(store):
    from faction.input.core import STUCK_S
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    feed(core, onn, fakes.key("KEY_DOWN", 1), 5.0)
    assert core.poll(6.0) == 5.0 + STUCK_S                  # inputd sleeps until then, not forever


def test_uinput_press_of_an_already_held_key_is_not_lost():
    from faction.input.emitter import UInputEmitter
    from evdev import ecodes

    class FakeUI:
        def __init__(self):
            self.out = []

        def write(self, t, c, v):
            self.out.append((c, v))

        def syn(self):
            pass

    e = UInputEmitter.__new__(UInputEmitter)
    e.ec, e.ui, e._down = ecodes, FakeUI(), {}
    k = ecodes.KEY_DOWN
    e.key("KEY_DOWN", 1)
    e.key("KEY_DOWN", 1)            # second remote, or the same one after a lost release
    assert e.ui.out == [(k, 1), (k, 0), (k, 1)]
    e.key("KEY_DOWN", 0)
    assert e._down == {}
    e.key("KEY_UP", 1)
    assert e.release_stale(1e12) == ["KEY_UP"]
    assert e.ui.out[-1] == (ecodes.KEY_UP, 0) and e._down == {}


def _mouse_sigs(sigs):
    return [s[1:] for s in sigs if s[0] == "MouseModeChanged"]


def test_siri_hold_play_pause_toggles_mouse_mode_tap_still_plays(store):
    from faction.input import siri
    t = [0.0]
    core, em, sigs = mk(store)
    core.clock = lambda: t[0]
    s = core.add_device(siri.device_info("aa:bb:cc:dd:ee:ff"))
    core.handle(s.id, Ev("EV_KEY", "KEY_PLAYPAUSE", 1)); core.handle(s.id, Ev("EV_SYN", "SYN_REPORT", 0))
    t[0] = 0.1
    core.handle(s.id, Ev("EV_KEY", "KEY_PLAYPAUSE", 0)); core.handle(s.id, Ev("EV_SYN", "SYN_REPORT", 0))
    assert ("key", "KEY_PLAYPAUSE", 1) in em.log and not core.mouse
    t[0] = 1.0
    core.handle(s.id, Ev("EV_KEY", "KEY_PLAYPAUSE", 1)); core.handle(s.id, Ev("EV_SYN", "SYN_REPORT", 0))
    t[0] = 1.8; core.poll()
    assert core.mouse and s.mapper.mode == "pointer"
    assert _mouse_sigs(sigs) == [(True, s.id, "hold Play/Pause")]
    t[0] = 2.0
    core.handle(s.id, Ev("EV_KEY", "KEY_PLAYPAUSE", 0)); core.handle(s.id, Ev("EV_SYN", "SYN_REPORT", 0))
    assert em.keys_pressed().count("KEY_PLAYPAUSE") == 1       # the hold didn't also play/pause
    t[0] = 3.0
    core.handle(s.id, Ev("EV_KEY", "KEY_PLAYPAUSE", 1)); core.handle(s.id, Ev("EV_SYN", "SYN_REPORT", 0))
    t[0] = 3.8; core.poll()
    assert not core.mouse and s.mapper.mode == "dpad"


def test_mouse_mode_takes_the_controller_back_from_a_game(store):
    core, em, sigs = mk(store)
    pad = core.add_device(fakes.xbox(), FakeHandle())
    core.set_mode("gamepad")
    assert not pad.handle.grabbed
    feed(core, pad, fakes.key("BTN_THUMBR", 1)); feed(core, pad, fakes.key("BTN_THUMBR", 0))
    assert core.mouse and pad.handle.grabbed and pad.mapper.mode == "pointer"
    assert _mouse_sigs(sigs)[-1] == (True, pad.id, "press the right stick")
    feed(core, pad, fakes.key("BTN_SOUTH", 1)); feed(core, pad, fakes.key("BTN_SOUTH", 0))
    assert em.keys_pressed()[-1] == "BTN_LEFT"                  # A clicks
    core.set_mode("dpad"); core.set_mode("gamepad")             # the overlay came and went
    assert core.mouse and pad.mapper.mode == "pointer"
    core.set_mouse(False, "auto")
    assert not core.mouse and not pad.handle.grabbed and pad.mapper.mode == "gamepad"
    assert _mouse_sigs(sigs)[-1] == (False, "auto", "")


def test_mouse_mode_arrows_move_the_cursor_anywhere(store):
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    core.inject_action("mouse_mode")
    assert core.mouse and _mouse_sigs(sigs) == [(True, "api", "")]
    feed(core, onn, fakes.key("KEY_RIGHT", 1))
    assert ("rel", 5, 0, 0, 0) in em.log
    feed(core, onn, fakes.key("KEY_RIGHT", 0))
    feed(core, onn, fakes.key("KEY_SELECT", 1)); feed(core, onn, fakes.key("KEY_SELECT", 0))
    assert em.keys_pressed()[-1] == "BTN_LEFT"
    assert core.mouse_hint(onn.id) == "hold Back"
    core.toggle_mouse()
    feed(core, onn, fakes.key("KEY_RIGHT", 1))
    assert em.keys_pressed()[-1] == "KEY_RIGHT"


def test_mouse_mode_is_in_the_remap_catalog(store):
    from faction.input.core import action_catalog, valid_action
    assert valid_action("mouse_mode")
    assert any(a["action"] == "mouse_mode" for a in action_catalog())


def _wheels(em):
    return [(e[3], e[4]) for e in em.log if e[0] == "rel" and (e[3] or e[4])]


def _edge_core(store):
    t = [0.0]
    core, em, sigs = mk(store)
    core.clock = lambda: t[0]
    core.set_screen(1000, 500)
    return core, em, t


def test_mouse_mode_recenters_the_cursor(store):
    core, em, t = _edge_core(store)
    core.set_mouse(True)
    assert em.log[-2:] == [("rel", -4000, -2000, 0, 0), ("rel", 500, 250, 0, 0)]
    assert core._pos == [500.0, 250.0]


def test_held_down_at_the_bottom_edge_scrolls_and_speeds_up(store):
    core, em, t = _edge_core(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    core.set_mouse(True)
    feed(core, onn, fakes.key("KEY_DOWN", 1), 0.0)
    times = []                                                   # when each wheel notch went out
    while t[0] < 4.0:
        t[0] += 1 / 60
        n = len(_wheels(em))
        core.poll()
        times += [t[0]] * sum(-wh for wh, _ in _wheels(em)[n:])
    w = _wheels(em)
    assert w and all(wh < 0 and hw == 0 for wh, hw in w)        # down = wheel down, never sideways
    assert core._pos[1] == 499
    first = times[0]
    early = sum(1 for x in times if x < first + 0.5)
    late = sum(1 for x in times if x >= 3.5)
    assert late >= early + 2                                     # speeds up while held
    feed(core, onn, fakes.key("KEY_DOWN", 0), t[0])
    n = len(_wheels(em))
    t[0] += 1
    core.poll()
    assert len(_wheels(em)) == n                                 # stops on release


def test_a_move_that_just_reaches_the_edge_does_not_scroll(store):
    core, em, t = _edge_core(store)
    core.set_mouse(True)
    for i in range(10):                     # a quick swipe: 0.15 s, ending well past the right edge
        t[0] = i * 0.015
        core.inject_pointer(120, 0)
    assert core._pos[0] == 999 and not _wheels(em)
    t[0] = 1.0                              # a new push later starts its dwell over
    core.inject_pointer(100, 0)
    assert not _wheels(em)


def test_pushing_against_an_edge_scrolls_that_way(store):
    core, em, t = _edge_core(store)
    core.set_mouse(True)
    for i in range(40):                     # keep pushing left for 0.6 s (a stick held over)
        t[0] = i * 0.015
        core.inject_pointer(-40, 0)
    w = _wheels(em)
    assert w and all(wh == 0 and hw < 0 for wh, hw in w)
    core.inject_pointer(30, 0)              # back off the edge: the push is over
    assert core._edge[0] is None


def test_edge_scroll_only_in_mouse_mode(store):
    core, em, t = _edge_core(store)
    for i in range(40):
        t[0] = i * 0.015
        core.inject_pointer(0, 80)
    assert not _wheels(em)


def test_held_actions_lists_what_a_remote_holds(store):
    """The shell asks this when a key keeps repeating, to spot a release the display server lost."""
    core, em, sigs = mk(store)
    onn = core.add_device(fakes.onn(), FakeHandle())
    assert core.held_actions() == []
    feed(core, onn, fakes.key("KEY_RIGHT", 1), 0.0)
    assert core.held_actions() == ["right"]
    feed(core, onn, fakes.key("KEY_RIGHT", 0), 0.5)
    assert core.held_actions() == []


def test_android_mode_keeps_volume_keys_from_android(store):
    core, emitter, _ = mk(store)
    assert core.set_mode("android")
    for a in ("vol_up", "vol_down", "mute"):
        core.inject_action(a)
    assert emitter.keys_pressed() == []             # the shell handles volume; Android would double it
    assert core.set_mode("dpad")
    core.inject_action("vol_up")
    assert emitter.keys_pressed() == ["KEY_VOLUMEUP"]


def test_android_mode_sends_androids_own_back_and_passes_pads_through(store):
    core, emitter, _ = mk(store)
    pad = core.add_device(fakes.xbox())
    assert core.set_mode("android")
    assert not pad.grabbed                          # Android's games get the controller
    core.inject_action("back")
    assert emitter.keys_pressed() == ["KEY_BACK"]   # not KEY_ESC, which apps may swallow


def test_android_app_mode_keeps_home_from_android(store):
    core, emitter, _ = mk(store)
    pad = core.add_device(fakes.xbox())
    assert core.set_mode("android_app")
    assert not pad.grabbed                          # pads still go to Android
    core.inject_action("home")
    core.inject_action("vol_up")
    assert emitter.keys_pressed() == []             # Home is Faction's: the app isn't sent to Android's launcher
    core.inject_action("back")
    assert emitter.keys_pressed() == ["KEY_BACK"]
    assert core.set_mode("android")
    core.inject_action("home")
    assert emitter.keys_pressed()[-1] == "KEY_HOMEPAGE"   # Android's own home screen still gets Home
