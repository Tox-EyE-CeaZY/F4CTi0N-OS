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


def siri_touch(x, y, state=4):
    """hidraw report 0xFC with one finger at (x, y) in remote coordinates (+y up)."""
    b = bytearray(14)
    b[0], b[1], b[3] = siri.REPORT_ID, 1, 0x32
    xx, yy = x & 0xFFF, y & 0xFFF
    b[7], b[8], b[9] = xx & 0xFF, (xx >> 8) | (yy & 0x0F) << 4, yy >> 4
    b[13] = state
    return bytes(b)


def test_siri_finger_decoding():
    assert siri.finger(siri_touch(-1000, 300)[7:14]) == (-1000, -300, 4)
    assert siri.finger(siri_touch(-182, -1074, 7)[7:14]) == (-182, 1074, 7)


def test_siri_touch_swipes_become_dpad_steps(store):
    info = siri.device_info("aa:bb:cc:dd:ee:ff")
    m = mk(store, info)
    assert m.profile["id"] == "apple-siri-remote"
    dec = siri.SiriDecoder()
    out = []
    for i, x in enumerate(range(-1800, -200, 80)):
        out += run(m, dec.feed(siri_touch(x, 0)), i * 0.01)
    rights = [o for o in out if o == Key("right", 1)]
    assert len(rights) >= 3
    out = run(m, dec.feed(siri_touch(-200, 0, state=7)), 0.2)   # lift frame
    assert Swipe("right") in out
    assert not dec.touching
    # buttons, in buttons-only reports
    fc = siri.REPORT_ID
    assert run(m, dec.feed(bytes([fc, 0, 0x10]))) == [Key("search", 1)]
    assert dec.feed(bytes([0xFB, 0, 0x01])) == []          # other report ids are ignored


def test_siri_buttons_only_report_ends_touch():
    dec = siri.SiriDecoder()
    dec.feed(siri_touch(-900, 0))
    assert dec.touching
    evs = dec.feed(bytes([siri.REPORT_ID, 0, 0]))
    assert siri.Ev("EV_KEY", "BTN_TOUCH", 0) in evs and not dec.touching


def test_release_all(store):
    m = mk(store, fakes.xbox())
    run(m, fakes.key("BTN_SOUTH", 1))
    run(m, fakes.absv("ABS_HAT0X", 1))
    rel = m.release_all()
    assert Key("select", 0) in rel and Key("right", 0) in rel


# ---- Siri Remote touch feel: easy swipes, edge clicks and taps, pointer mode -----------------
# Points below are in screen coordinates (+y down), the way the mapper sees them.

def st(x, y, state=4, buttons=0):
    b = bytearray(siri_touch(x, -y, state))
    b[2] = buttons
    return bytes(b)


def siri_mapper(store, touch_pointer=False):
    m = mk(store, siri.device_info("aa:bb:cc:dd:ee:ff"))
    m.touch_pointer = touch_pointer
    return m, siri.SiriDecoder()


def drag(m, dec, pts, t0=0.0, dt=0.01, release=True):
    """Feed touch frames at pts, then the lift frame. Returns (outputs, time after the last)."""
    out, t = [], t0
    for x, y in pts:
        out += run(m, dec.feed(st(x, y)), t)
        t += dt
    if release:
        out += run(m, dec.feed(st(pts[-1][0], pts[-1][1], state=7)), t)
    return out, t


def line(x0, y0, x1, y1, n=16):
    return [(x0 + (x1 - x0) * i // (n - 1), y0 + (y1 - y0) * i // (n - 1)) for i in range(n)]


def arrows(out):
    return [o for o in out if isinstance(o, Key) and o.action in ("left", "right", "up", "down")]


def test_siri_short_swipe_moves_focus_once(store):
    m, dec = siri_mapper(store)
    # about 12% of the pad width in 0.15 s: used to need about 30%
    out, _ = drag(m, dec, line(-1100, 200, -900, 200))
    assert out.count(Key("right", 1)) == 1
    out, _ = drag(m, dec, line(-900, 200, -1100, 200), t0=2.0)
    assert out.count(Key("left", 1)) == 1
    out, _ = drag(m, dec, line(-1000, 0, -1000, 200), t0=4.0)
    assert out.count(Key("down", 1)) == 1
    out, _ = drag(m, dec, line(-1000, 200, -1000, 0), t0=6.0)
    assert out.count(Key("up", 1)) == 1


def test_siri_tiny_flick_still_counts(store):
    m, dec = siri_mapper(store)
    out, _ = drag(m, dec, line(-1000, 200, -850, 200, n=16))        # about 7% of the pad after the noisy ends
    assert out.count(Key("right", 1)) == 1


def test_siri_landing_noise_is_not_a_swipe(store):
    m, dec = siri_mapper(store)
    pts = [(-1300, 200), (-1100, 200)] + [(-1000, 200)] * 12        # jumpy landing, then still
    out, _ = drag(m, dec, pts)
    assert not arrows(out)


def test_siri_long_drag_keeps_stepping(store):
    m, dec = siri_mapper(store)
    out, _ = drag(m, dec, line(-1700, 200, -300, 200, n=40))
    assert out.count(Key("right", 1)) >= 6


def test_siri_click_edges_are_arrows_center_is_select(store):
    cases = [((-1000, 225), "select"), ((-1000, -480), "up"), ((-1000, 950), "down"),
             ((-1750, 225), "left"), ((-250, 225), "right")]
    for (x, y), want in cases:
        m, dec = siri_mapper(store)
        _, t = drag(m, dec, [(x, y)] * 6, release=False)
        out = run(m, dec.feed(st(x, y, buttons=0x80)), t)            # click
        assert Key(want, 1) in out, (x, y, want, out)
        out = run(m, dec.feed(st(x, y)), t + 0.1)                    # click released
        assert Key(want, 0) in out
        out = run(m, dec.feed(st(x, y, state=7)), t + 0.2)           # lift after a click: no tap
        assert not arrows(out)


def test_siri_tap_on_edge_is_one_arrow_center_tap_does_nothing(store):
    m, dec = siri_mapper(store)
    out, _ = drag(m, dec, [(-250, 225)] * 8)                         # 80 ms tap on the right edge
    assert out.count(Key("right", 1)) == 1
    m, dec = siri_mapper(store)
    out, _ = drag(m, dec, [(-1000, 225)] * 8)
    assert not [o for o in out if isinstance(o, Key)]


def test_siri_pointer_mode_moves_mouse_and_taps_click(store):
    m, dec = siri_mapper(store, touch_pointer=True)
    out, _ = drag(m, dec, line(-1200, 200, -800, 200))
    moves = [o for o in out if isinstance(o, Pointer)]
    assert moves and sum(p.dx for p in moves) > 300
    assert not [o for o in out if isinstance(o, Key)]
    out, _ = drag(m, dec, [(-1000, 225)] * 8, t0=3.0)                # light tap
    assert Click("left", 1) in out and Click("left", 0) in out
    # a physical click is a left click wherever on the surface it lands, and no tap on top of it
    m, dec = siri_mapper(store, touch_pointer=True)
    _, t = drag(m, dec, [(-250, 225)] * 6, release=False)
    out = run(m, dec.feed(st(-250, 225, buttons=0x80)), t)
    assert Click("left", 1) in out and not [o for o in out if isinstance(o, Key)]
    run(m, dec.feed(st(-250, 225)), t + 0.1)
    out = run(m, dec.feed(st(-250, 225, state=7)), t + 0.15)
    assert Click("left", 1) not in out


def test_touch_pointer_only_affects_the_touch_remote(store):
    m = mk(store, fakes.onn())
    m.touch_pointer = True
    assert run(m, fakes.key("KEY_SELECT", 1))[0] == Key("select", 1)  # Enter stays Enter
