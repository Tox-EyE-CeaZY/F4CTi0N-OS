from faction.input.classify import classify
from faction.input.events import Button, Click, Ev, Key, Pointer, Scroll, Swipe
from faction.input.mapper import Mapper
from faction.input import siri
import input_fakes as fakes


def mk(store, info):
    k = classify(info)
    return Mapper(info, k, store.resolve(info, k))


def run(m, evs, t=0.0):
    out = []
    for e in evs:
        out += m.feed(e, t)
    return [o for o in out if not type(o).__name__ == "Learnable"]


def test_xbox_buttons_and_raw(store):
    m = mk(store, fakes.xbox())
    assert run(m, fakes.key("BTN_SOUTH", 1)) == [Button("a"), Key("select", 1)]
    assert run(m, fakes.key("BTN_SOUTH", 0)) == [Key("select", 0)]
    # Guide has a hold rule (hold = mode switcher), so a tap emits home on release
    assert run(m, fakes.key("BTN_MODE", 1), 0.0) == [Button("guide")]
    assert run(m, fakes.key("BTN_MODE", 0), 0.1) == [Key("home", 1), Key("home", 0)]
    assert run(m, fakes.key("BTN_WEST", 1))[0] == Button("x")
    assert run(m, fakes.key("BTN_SOUTH", 2)) == []          # kernel repeat ignored


def test_hat_and_stick_hysteresis(store):
    m = mk(store, fakes.xbox())
    assert run(m, fakes.absv("ABS_HAT0Y", -1)) == [Button("up"), Key("up", 1)]
    assert run(m, fakes.absv("ABS_HAT0Y", 0)) == [Key("up", 0)]
    assert run(m, fakes.absv("ABS_X", 30000)) == [Button("right"), Key("right", 1)]
    assert run(m, fakes.absv("ABS_X", 16000)) == []          # between thresholds: still held
    assert run(m, fakes.absv("ABS_X", 3000)) == [Key("right", 0)]
    assert run(m, fakes.absv("ABS_X", -30000)) == [Button("left"), Key("left", 1)]


def test_triggers(store):
    m = mk(store, fakes.xbox())
    assert run(m, fakes.absv("ABS_RZ", 900)) == [Key("next", 1)]
    assert run(m, fakes.absv("ABS_RZ", 500)) == []
    assert run(m, fakes.absv("ABS_RZ", 10)) == [Key("next", 0)]


def test_pointer_mode_stick_moves_cursor_and_a_clicks(store):
    m = mk(store, fakes.xbox())
    m.mode = "pointer"
    run(m, fakes.absv("ABS_X", 32767))
    out = m.poll(0.0) + m.poll(0.05)
    assert any(isinstance(o, Pointer) and o.dx > 0 for o in out)
    run(m, fakes.absv("ABS_RY", -32767))
    assert any(isinstance(o, Scroll) and o.dy > 0 for o in m.poll(0.2))
    assert run(m, fakes.key("BTN_SOUTH", 1))[-1] == Click("left", 1)
    assert m.next_deadline(0.2) is not None


def test_apple_ir_ring_is_a_dpad_and_menu_hold_is_home(store):
    m = mk(store, fakes.apple_ir())
    assert run(m, fakes.key("KEY_VOLUMEUP", 1)) == [Key("up", 1)]
    assert run(m, fakes.key("KEY_FORWARD", 1)) == [Key("right", 1)]
    # short Menu press -> back
    assert run(m, fakes.key("KEY_MENU", 1), 0.0) == []
    assert run(m, fakes.key("KEY_MENU", 0), 0.2) == [Key("back", 1), Key("back", 0)]
    # long Menu press -> home, release emits nothing
    run(m, fakes.key("KEY_MENU", 1), 1.0)
    assert m.next_deadline(1.0) == 1.7
    assert m.poll(1.8) == [Key("home", 1), Key("home", 0)]
    assert run(m, fakes.key("KEY_MENU", 0), 2.0) == []


def test_onn_remote(store):
    m = mk(store, fakes.onn())
    assert run(m, fakes.key("KEY_SELECT", 1)) == [Key("select", 1)]
    assert run(m, fakes.key("KEY_BACK", 1)) == [Key("back", 1)]
    assert run(m, fakes.key("KEY_ASSISTANT", 1)) == [Key("search", 1)]
    assert run(m, fakes.key("KEY_HOMEPAGE", 1), 0) == []            # hold-able
    assert run(m, fakes.key("KEY_HOMEPAGE", 0), 0.1) == [Key("home", 1), Key("home", 0)]


def test_ir_scancode_only_press(store, tmp_path):
    info = fakes.rc_ir()
    store.bind(info.id, "scan:0x800f0422", "play_pause")
    m = mk(store, info)
    out = m.feed(Ev("EV_MSC", "MSC_SCAN", 0x800F0422), 0) + m.feed(Ev("EV_SYN", "SYN_REPORT", 0), 0)
    assert out[0].code == "scan:0x800f0422"
    assert out[1:] == [Key("play_pause", 1), Key("play_pause", 0)]


def test_siri_touch_swipes_become_dpad_steps(store):
    info = siri.device_info("aa:bb:cc:dd:ee:ff")
    m = mk(store, info)
    assert m.profile["id"] == "apple-siri-remote"
    dec = siri.SiriDecoder()

    def touch(x, y):
        b = bytearray(13)
        b[0], b[2] = 1, siri.TOUCH_MARK
        b[6], b[7], b[8] = x % 255, x // 255, y & 0xFF
        return bytes(b)

    out = []
    for i, x in enumerate(range(100, 1900, 100)):
        out += run(m, dec.feed(touch(x, 10)), i * 0.01)
    rights = [o for o in out if o == Key("right", 1)]
    assert len(rights) >= 3
    out = run(m, dec.feed(bytes([0, 0])), 0.2)
    assert Swipe("right") in out
    # buttons
    assert run(m, dec.feed(bytes([0, 0x80])))[0] == Key("select", 1)
    assert run(m, dec.feed(bytes([0, 0x00]))) == [Key("select", 0)]
    assert run(m, dec.feed(bytes([0, 0x10]))) == [Key("search", 1)]


def test_release_all(store):
    m = mk(store, fakes.xbox())
    run(m, fakes.key("BTN_SOUTH", 1))
    run(m, fakes.absv("ABS_HAT0X", 1))
    rel = m.release_all()
    assert Key("select", 0) in rel and Key("right", 0) in rel
