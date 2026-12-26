"""Keys that reach a shell window Qt hasn't activated are not dropped: the focus is taken back and
the presses are replayed in order (the MacBook freeze: Select clicked, nothing moved, only a restart helped)."""
import pytest
from conftest import spin

QML = b"""
import QtQuick
import QtQuick.Window
Window {
    width: 400; height: 200; visible: true
    id: w
    property string got: ""
    Item { anchors.fill: parent; focus: true; Keys.onPressed: (e) => { w.got += e.key + "," } }
}
"""


@pytest.fixture
def rig(qapp):
    from PySide6.QtCore import QByteArray, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from faction_shell.focusfix import KeyFocusRescue
    eng = QQmlApplicationEngine()
    eng.loadData(QByteArray(QML), QUrl("file:///t.qml"))
    win = eng.rootObjects()[0]
    state = {"focus": None, "bounces": 0}
    r = KeyFocusRescue(qapp, refocus=lambda w: (state.__setitem__("bounces", state["bounces"] + 1),
                                                 state.__setitem__("focus", w)),
                       focus_window=lambda: state["focus"])
    qapp.installEventFilter(r)
    spin(qapp, 50)
    yield r, win, state
    qapp.removeEventFilter(r)
    win.close()


def got(win):
    return [int(x) for x in win.property("got").split(",") if x]


def press(qapp, win, k):
    from PySide6.QtTest import QTest       # real (spontaneous) key events, like X's
    QTest.keyClick(win, k)
    spin(qapp, 10)


def test_keys_on_unfocused_window_refocus_and_replay(qapp, rig):
    from PySide6.QtCore import Qt
    r, win, state = rig
    press(qapp, win, Qt.Key_Down)
    press(qapp, win, Qt.Key_Return)
    assert state["bounces"] == 1                     # one recovery for the burst
    spin(qapp, 300, until=lambda: len(got(win)) == 2)
    assert got(win) == [int(Qt.Key_Down), int(Qt.Key_Return)]
    assert r.rescues == 1


def test_focused_window_untouched(qapp, rig):
    from PySide6.QtCore import Qt
    r, win, state = rig
    state["focus"] = win
    press(qapp, win, Qt.Key_Up)
    spin(qapp, 100)
    assert got(win) == [int(Qt.Key_Up)]
    assert state["bounces"] == 0 and r.rescues == 0


def test_gives_up_when_focus_never_returns(qapp, rig):
    from PySide6.QtCore import Qt
    r, win, state = rig
    r._refocus_fn = lambda w: state.__setitem__("bounces", state["bounces"] + 1)   # focus stays away
    press(qapp, win, Qt.Key_Left)
    spin(qapp, 600)
    assert got(win) == []     # swallowed, and no endless retry loop
    assert r._window is None and r._pending == []
    assert state["bounces"] == 2                     # first bounce + one retry, then it stops


# ---- X focus on nothing: the remote's D-Bus action triggers the repair ----

def _rescue_for(qapp, win, focus, shown, state):
    from faction_shell.focusfix import KeyFocusRescue
    bounced = []
    r = KeyFocusRescue(qapp, refocus=lambda w: state.__setitem__("focus", w),
                       focus_window=lambda: state["focus"], main=win,
                       x_state=lambda: (focus, shown), bounce=bounced.append)
    return r, bounced


def test_action_with_no_x_focus_gives_shell_the_keys_and_replays(qapp, rig):
    from PySide6.QtCore import Qt
    _r, win, state = rig
    r, bounced = _rescue_for(qapp, win, 0, 0, state)
    assert r.on_remote_action("down") is True
    spin(qapp, 300, until=lambda: got(win) == [int(Qt.Key_Down)])
    assert got(win) == [int(Qt.Key_Down)] and bounced == []


def test_action_when_shell_has_x_focus_does_nothing(qapp, rig):
    _r, win, state = rig
    r, bounced = _rescue_for(qapp, win, int(win.winId()), int(win.winId()), state)
    assert r.on_remote_action("down") is False
    spin(qapp, 100)
    assert got(win) == [] and bounced == []


def test_action_when_an_app_has_x_focus_does_nothing(qapp, rig):
    _r, win, state = rig
    r, bounced = _rescue_for(qapp, win, 0x800003, 0x800003, state)
    assert r.on_remote_action("select") is False and bounced == []


def test_action_with_no_x_focus_while_an_app_is_shown_focuses_the_app(qapp, rig):
    _r, win, state = rig
    r, bounced = _rescue_for(qapp, win, 0, 0x800003, state)
    assert r.on_remote_action("left") is True
    spin(qapp, 100)
    assert bounced == [0x800003] and got(win) == []         # keys belong to the app, nothing replayed here


# ---- keys going somewhere else although the shell is on screen: deliver the press ourselves ----

def test_press_that_never_arrives_as_a_key_is_delivered(qapp, rig):
    from PySide6.QtCore import Qt
    _r, win, state = rig
    state["focus"] = win
    r, _b = _rescue_for(qapp, win, int(win.winId()), int(win.winId()), state)
    lost = []
    r._on_lost = lambda: lost.append(1)
    assert r.on_remote_action("down") is False          # nothing wrong yet
    spin(qapp, 700, until=lambda: got(win) == [int(Qt.Key_Down)])
    assert got(win) == [int(Qt.Key_Down)] and lost == [1]


def test_press_that_arrives_is_not_delivered_twice(qapp, rig):
    from PySide6.QtCore import Qt
    _r, win, state = rig
    state["focus"] = win
    r, _b = _rescue_for(qapp, win, int(win.winId()), int(win.winId()), state)
    qapp.installEventFilter(r)
    try:
        r.on_remote_action("down")
        press(qapp, win, Qt.Key_Down)                   # the real key, a moment later
        spin(qapp, 700)
    finally:
        qapp.removeEventFilter(r)
    assert got(win) == [int(Qt.Key_Down)]


def test_mouse_mode_presses_are_not_verified(qapp, rig):
    _r, win, state = rig
    state["focus"] = win
    r, _b = _rescue_for(qapp, win, int(win.winId()), int(win.winId()), state)
    r.on_bus_signal("Input", "MouseModeChanged", [True, "dev", ""])
    r.on_bus_signal("Input", "Action", ["select", "dev"])
    spin(qapp, 700)
    assert got(win) == []


def test_real_key_arriving_after_our_delivery_is_dropped(qapp, rig):
    """The MacBook under load: the key came after 400 ms, we had already delivered it -> it ran twice."""
    from PySide6.QtCore import Qt
    _r, win, state = rig
    state["focus"] = win
    r, _b = _rescue_for(qapp, win, int(win.winId()), int(win.winId()), state)
    qapp.removeEventFilter(_r)
    qapp.installEventFilter(r)
    try:
        r.on_remote_action("left")
        spin(qapp, 600, until=lambda: got(win) == [int(Qt.Key_Left)])
        press(qapp, win, Qt.Key_Left)                   # the real key, late
        spin(qapp, 100)
        assert got(win) == [int(Qt.Key_Left)]
        spin(qapp, 1100)
        press(qapp, win, Qt.Key_Left)                   # a new press later goes through
        spin(qapp, 100)
        assert got(win) == [int(Qt.Key_Left), int(Qt.Key_Left)]
    finally:
        qapp.removeEventFilter(r)
        qapp.installEventFilter(_r)


def test_nothing_is_delivered_while_an_app_is_in_front(qapp, rig):
    """2026-12-26: the Equalizer was on screen, the check misread where keys went, and Home got
    the presses (and was pulled over the app)."""
    _r, win, state = rig
    state["focus"] = win
    r, _b = _rescue_for(qapp, win, int(win.winId()), int(win.winId()), state)
    lost = []
    r._on_lost = lambda: lost.append(1)
    r._app_in_front = lambda: True
    assert r.on_remote_action("right") is False
    spin(qapp, 700)
    assert got(win) == [] and lost == []



class _Ev:
    def __init__(self, key, repeat):
        self._k, self._r = key, repeat

    def key(self):
        return self._k

    def isAutoRepeat(self):
        return self._r


def _stuck_rig(qapp, held):
    from faction_shell.focusfix import KeyFocusRescue
    r = KeyFocusRescue(qapp, focus_window=lambda: None)
    now = [100.0]
    r.clock = lambda: now[0]
    asked = []
    r._held = lambda cb: (asked.append(1), cb(held))
    return r, now, asked


def _hold(r, now, key, seconds, step=0.04):
    from PySide6.QtCore import QEvent
    dropped = []
    t_end = now[0] + seconds
    while now[0] < t_end:
        now[0] += step
        dropped.append(r._stuck_filter(QEvent.KeyPress, _Ev(key, True)))
    return dropped


def test_repeating_key_nobody_holds_is_ignored_until_its_release(qapp):
    """2026-12-26: Xwayland kept Right down and repeated it until the shell restarted."""
    from PySide6.QtCore import QEvent, Qt
    r, now, asked = _stuck_rig(qapp, [])
    right = int(Qt.Key_Right)
    assert r._stuck_filter(QEvent.KeyPress, _Ev(right, False)) is False   # the press itself
    d = _hold(r, now, right, 0.9)
    assert not any(d) and asked == []                                   # a normal short hold
    d = _hold(r, now, right, 1.0)
    assert asked == [1] and d[-1] is True                                # asked once, then ignored
    assert r._stuck_filter(QEvent.KeyPress, _Ev(int(Qt.Key_Up), False)) is False   # other keys work
    assert r._stuck_filter(QEvent.KeyRelease, _Ev(right, False)) is False
    assert _hold(r, now, right, 0.2) == [False] * 5                      # the release cleared it


def test_repeating_key_a_remote_really_holds_keeps_repeating(qapp):
    from PySide6.QtCore import QEvent, Qt
    r, now, asked = _stuck_rig(qapp, ["right"])
    right = int(Qt.Key_Right)
    r._stuck_filter(QEvent.KeyPress, _Ev(right, False))
    assert not any(_hold(r, now, right, 3.0)) and asked == [1]
