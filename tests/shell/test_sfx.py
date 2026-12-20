"""Navigation sounds: tick when focus moves, blip on Select/Back, nothing when off or when nothing moved."""
import pytest
from conftest import spin

QML = b"""
import QtQuick
import QtQuick.Window
Window {
    width: 400; height: 200; visible: true
    Row {
        Rectangle { id: a; objectName: "a"; width: 50; height: 50; focus: true; KeyNavigation.right: b }
        Rectangle { id: b; objectName: "b"; width: 50; height: 50; KeyNavigation.left: a }
        ListView { id: tabs; objectName: "tabs"; width: 200; height: 50; orientation: ListView.Horizontal
                   model: 3; keyNavigationEnabled: true
                   delegate: Item { width: 50; height: 50 } }
        TextInput { id: field; objectName: "field"; width: 100; height: 50 }
    }
}
"""


class FakeSettings:
    def __init__(self, **v):
        self.v = v

    def get(self, k):
        return self.v.get(k)


class FakePower:
    screenOff = False


@pytest.fixture
def rig(qapp, tmp_path):
    from PySide6.QtCore import QByteArray, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from faction_shell.sfx import Sfx
    settings = FakeSettings()
    sfx = Sfx(settings, FakePower(), tmp_path)
    sfx._fx = {}                          # don't open an audio device in tests
    eng = QQmlApplicationEngine()
    eng.loadData(QByteArray(QML), QUrl("file:///t.qml"))
    win = eng.rootObjects()[0]
    sfx.attach(win)
    qapp.installEventFilter(sfx)
    spin(qapp, 50)
    yield sfx, win, settings
    qapp.removeEventFilter(sfx)
    win.close()


def key(qapp, win, k, repeat=False):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QGuiApplication, QKeyEvent
    for t in (QEvent.KeyPress, QEvent.KeyRelease):
        QGuiApplication.sendEvent(win, QKeyEvent(t, k, Qt.NoModifier, "", repeat))
    spin(qapp, 60)


def test_move_select_back(qapp, rig):
    from PySide6.QtCore import Qt
    sfx, win, _ = rig
    key(qapp, win, Qt.Key_Right)
    assert sfx.played == ["move"]
    key(qapp, win, Qt.Key_Right)          # b has no right neighbour: nothing moved, no tick
    assert sfx.played == ["move"]
    key(qapp, win, Qt.Key_Return)
    key(qapp, win, Qt.Key_Escape)
    assert sfx.played == ["move", "select", "back"]


def test_list_index_move_counts(qapp, rig):
    from PySide6.QtCore import Qt
    sfx, win, _ = rig
    win.findChild(object, "tabs").forceActiveFocus()
    spin(qapp, 20)
    key(qapp, win, Qt.Key_Right)          # focus stays on the ListView, its currentIndex moves
    assert sfx.played == ["move"]


def test_typing_and_repeats_are_quiet(qapp, rig):
    from PySide6.QtCore import Qt
    sfx, win, _ = rig
    key(qapp, win, Qt.Key_Return, repeat=True)
    win.findChild(object, "field").forceActiveFocus()
    spin(qapp, 20)
    key(qapp, win, Qt.Key_Backspace)
    key(qapp, win, Qt.Key_Space)
    assert sfx.played == []


def test_setting_off(qapp, rig):
    from PySide6.QtCore import Qt
    sfx, win, settings = rig
    settings.v["ui.sounds"] = False
    key(qapp, win, Qt.Key_Right)
    key(qapp, win, Qt.Key_Return)
    assert sfx.played == []
