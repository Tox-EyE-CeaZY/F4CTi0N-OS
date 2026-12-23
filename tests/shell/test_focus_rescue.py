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
