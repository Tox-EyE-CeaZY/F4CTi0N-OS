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
    assert run(m, fakes.key("KEY_BACK", 1), 0) == []                # hold Back = mouse mode
    assert run(m, fakes.key("KEY_BACK", 0), 0.1) == [Key("back", 1), Key("back", 0)]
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
    assert 3 <= out.count(Key("right", 1)) <= 5           # one step per ~18% of the pad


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


def test_siri_tap_on_edge_is_off_by_default_and_one_arrow_when_on(store):
    m, dec = siri_mapper(store)
    out, _ = drag(m, dec, [(-250, 225)] * 8)                         # 80 ms tap on the right edge
    assert not arrows(out)
    m, dec = siri_mapper(store)
    m.profile = {**m.profile, "touch": {**m.profile["touch"], "tap_edges": 1}}
    out, _ = drag(m, dec, [(-250, 225)] * 8)
    assert out.count(Key("right", 1)) == 1
    m, dec = siri_mapper(store)
    out, _ = drag(m, dec, [(-1000, 225)] * 8)
    assert not [o for o in out if isinstance(o, Key)]


def polled(m, dec, reports, until, timeline=None):
    """Feed (time, report) pairs and run the mapper's timers the way the daemon does: at the
    mapper's next deadline and whenever a report arrives. timeline gets (time, outputs) per poll."""
    out, t, i = [], 0.0, 0
    reports = sorted(reports, key=lambda r: r[0])
    while t <= until:
        while i < len(reports) and reports[i][0] <= t:
            out += run(m, dec.feed(reports[i][1], reports[i][0]), reports[i][0])
            i += 1
        o = m.poll(t)
        out += o
        if timeline is not None:
            timeline.append((t, o))
        d = m.next_deadline(t)
        nxt = reports[i][0] if i < len(reports) else until + 1
        t = min(d if d is not None else nxt, nxt) if d is not None or i < len(reports) else until + 1
    return out


def test_siri_pointer_mode_moves_mouse_and_taps_click(store):
    m, dec = siri_mapper(store, touch_pointer=True)
    pts = line(-1200, 200, -800, 200)
    reps = [(i * 0.01, st(x, y)) for i, (x, y) in enumerate(pts)]
    reps.append((len(pts) * 0.01, st(*pts[-1], state=7)))
    out = polled(m, dec, reps, 1.0)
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


def stamped(x, y, ticks, state=4):
    b = bytearray(st(x, y, state))
    b[4], b[5] = ticks & 0xFF, (ticks >> 8) & 0xFF
    return bytes(b)


def test_siri_pointer_is_steady_when_bluetooth_bunches_reports(store):
    """Reports made every 10 ms but delivered in pairs every 20 ms: the cursor still moves at an
    even pace instead of jumping once per pair, and nothing is lost."""
    m, dec = siri_mapper(store, touch_pointer=True)
    n = 60
    reps = []
    for i in range(n):
        arrive = 0.02 * (i // 2 + 1)               # pairs, both at the end of each 20 ms
        reps.append((arrive, stamped(-1600 + 20 * i, 200, 65500 + 20 * i)))   # clock wraps too
    reps.append((0.02 * (n // 2 + 1), stamped(-1600 + 20 * (n - 1), 200, 65500 + 20 * n, state=7)))
    tl = []
    out = polled(m, dec, reps, 1.5, tl)
    moves = [o.dx for o in out if isinstance(o, Pointer)]
    assert all(o.dy == 0 for o in out if isinstance(o, Pointer))
    # all the motion arrives (after the 4 landing frames), accelerated for this speed
    from faction.input.mapper import POINTER_GAIN_MAX, POINTER_GAIN_MIN
    base = 20 * (n - 5) * 1920 * 1.4 / (siri.X_RANGE.max - siri.X_RANGE.min)
    assert base * POINTER_GAIN_MIN < sum(moves) < base * POINTER_GAIN_MAX
    rx = siri.X_RANGE.max - siri.X_RANGE.min
    gain = POINTER_GAIN_MIN + (POINTER_GAIN_MAX - POINTER_GAIN_MIN) * min(1, 2000 / rx / 1.5)
    scale = 1920 * 1.4 / rx * gain
    # cursor position against time is a straight line while the finger moves (no stair steps):
    # the raw reports would give 2 x ~60 px every 20 ms instead
    pos, track = 0, []
    for t, o in tl:
        pos += sum(p.dx for p in o if isinstance(p, Pointer))
        track.append((t, pos))
    mid = [(t, p) for t, p in track if 0.12 <= t <= 0.55]
    (t0, p0), (t1, p1) = mid[0], mid[-1]
    v = (p1 - p0) / (t1 - t0)
    assert abs(v - 2000 * scale) < 0.08 * 2000 * scale        # 20 units per 10 ms
    assert max(abs(p - (p0 + v * (t - t0))) for t, p in mid) <= 4      # stairs would be ~60
    # and at most two report intervals behind (link here: 10 ms late every other report)
    last_move = max(t for t, o in tl if any(isinstance(p, Pointer) for p in o))
    assert last_move - reps[-1][0] <= 0.021


def test_siri_decoder_stamps_touch_reports_and_unwraps_the_clock():
    dec = siri.SiriDecoder()
    ts = []
    for i, ticks in enumerate([65480, 65500, 65520, 4, 24]):        # wraps after 65535
        evs = dec.feed(stamped(-1000, 0, ticks % 65536), 0.01 * i)
        ts += [e.value for e in evs if e.code == "MSC_TIMESTAMP"]
    assert [b - a for a, b in zip(ts, ts[1:])] == [10000, 10000, 10000, 10000]
    # a long sleep (several wraps) still comes out at roughly the right time
    evs = dec.feed(stamped(-1000, 0, (24 + 2000 * 100) % 65536), 0.04 + 100)
    (t,) = [e.value for e in evs if e.code == "MSC_TIMESTAMP"]
    assert abs(t - ts[-1] - 100_000_000) < 1000


def test_siri_click_in_pointer_mode_lands_where_the_finger_is(store):
    m, dec = siri_mapper(store, touch_pointer=True)
    pts = line(-1200, 200, -800, 200)
    out = []
    for i, (x, y) in enumerate(pts):
        out += run(m, dec.feed(stamped(x, y, 20 * i), i * 0.01), i * 0.01)
    click = run(m, dec.feed(stamped(-800, 200, 20 * len(pts)) [:2] + bytes([0x80]) +
                stamped(-800, 200, 20 * len(pts))[3:], 0.2), 0.2)
    i = click.index(Click("left", 1))
    assert any(isinstance(o, Pointer) for o in click[:i])    # caught up before the click...
    assert m._rs.flush() == (0.0, 0.0)                        # ... with nothing left to play


def test_link_stats():
    arr = [(0.02 * (i // 2), 0.01 * i) for i in range(40)]
    line_ = siri.link_stats(arr)
    assert "remote every 10 ms" in line_ and "51% bunched" in line_ and "max 20 ms" in line_
    assert siri.link_stats(arr[:5]) is None


def test_siri_landing_drag_does_not_step_the_wrong_way(store):
    """A real swipe up (open-appleremote capture): the thumb lands and drags 550 units DOWN for
    80 ms before swiping up. That used to step down first; now only up."""
    ys = [-148, 46, 165, 257, 318, 357, 379, 391, 398, 397, 387, 321, 232, 119, -11, -207, -294,
          -351, -429]
    xs = [-1018, -912, -883, -879, -889, -900, -908, -913, -916, -919, -933, -955, -975, -995,
          -1021, -1071, -1098, -1126, -1174]
    m, dec = siri_mapper(store)
    out, _ = drag(m, dec, list(zip(xs, ys)))
    assert Key("down", 1) not in out
    assert 1 <= out.count(Key("up", 1)) <= 3


def test_siri_quick_flick_is_one_step(store):
    m, dec = siri_mapper(store)
    xs = [-1718, -1686, -1593, -1441, -1238, -916, -572, -438]       # captured flick, 70 ms
    out, _ = drag(m, dec, [(x, 300) for x in xs])
    assert arrows(out) == [Key("right", 1), Key("right", 0)]
