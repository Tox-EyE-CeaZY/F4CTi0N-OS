"""The newest overlay is drawn on top and owns the remote, whatever z its type starts at.

Regression: holding Home for the quick menu (z 60) while button setup (z 70) was open put the
menu underneath, and the remote then drove the hidden menu.
"""
from pathlib import Path

import pytest

from conftest import spin

QML_DIR = Path(__file__).resolve().parents[2] / "shell" / "qml"

SCENE = b"""
import QtQuick
import QtQuick.Window
import Faction

Window {
    id: win
    width: 640; height: 360; visible: true
    Component.onCompleted: Nav.window = win
    Connections { target: win; function onActiveFocusItemChanged() { Nav.guardFocus() } }
    FocusScope {
        id: root; anchors.fill: parent; focus: true
        Item { id: page; objectName: "page"; focus: true }
        Overlay { id: quick; objectName: "quick"; z: 60
                  FocusScope { objectName: "quickList"; focus: true; width: 10; height: 10 } }
        Overlay { id: remap; objectName: "remap"; z: 70
                  FocusScope { id: remapList; objectName: "remapList"; focus: true; width: 10; height: 10 } }
        Overlay { id: osk; objectName: "osk"; z: 90; property bool modalKeys: true
                  FocusScope { objectName: "oskKeys"; focus: true; width: 10; height: 10 } }
    }
    function ov(n) { return n === "quick" ? quick : n === "remap" ? remap : osk }
    function open(n) { ov(n).show() }
    function close(n) { ov(n).hide() }
    function zOf(n) { return ov(n).z }
    function grabPage() { page.forceActiveFocus() }
    function grabRemap() { remapList.forceActiveFocus() }
    function focusName() { return win.activeFocusItem ? (win.activeFocusItem.objectName || "") : "" }
    function topName() { return Nav.top() ? Nav.top().objectName : "" }
}
"""


@pytest.fixture
def scene(qapp):
    pytest.importorskip("PySide6.QtQuick")
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    eng = QQmlApplicationEngine()
    eng.addImportPath(str(QML_DIR))
    errors = []
    eng.warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
    eng.loadData(SCENE, QUrl.fromLocalFile(str(QML_DIR / "scene.qml")))
    assert eng.rootObjects(), errors
    win = eng.rootObjects()[0]
    spin(qapp, 100)
    yield win
    win.close()
    eng.deleteLater()
    spin(qapp, 50)


def call(win, name, *args):
    from PySide6.QtCore import QMetaObject, Q_ARG, Q_RETURN_ARG, Qt
    return QMetaObject.invokeMethod(win, name, Qt.DirectConnection, Q_RETURN_ARG("QVariant"),
                                    *[Q_ARG("QVariant", a) for a in args])


def show(qapp, win, name):
    call(win, "open", name)
    spin(qapp, 50)


def hide(qapp, win, name):
    call(win, "close", name)
    spin(qapp, 50)


def z(win, name):
    return call(win, "zOf", name)


def test_quick_menu_over_button_setup(qapp, scene):
    show(qapp, scene, "remap")
    assert call(scene, "focusName") == "remapList"
    show(qapp, scene, "quick")                     # hold Home while setup is open
    assert z(scene, "quick") > z(scene, "remap")
    assert call(scene, "topName") == "quick"
    assert call(scene, "focusName") == "quickList"
    hide(qapp, scene, "quick")
    assert call(scene, "focusName") == "remapList"


def test_buried_panel_cannot_take_the_remote(qapp, scene):
    show(qapp, scene, "remap")
    show(qapp, scene, "quick")
    call(scene, "grabRemap")                       # e.g. setup's list reloading under the menu
    spin(qapp, 50)
    assert call(scene, "focusName") == "quickList"


def test_closing_a_buried_panel_leaves_keys_on_top(qapp, scene):
    show(qapp, scene, "remap")
    show(qapp, scene, "quick")
    hide(qapp, scene, "remap")
    assert call(scene, "focusName") == "quickList"
    hide(qapp, scene, "quick")
    assert call(scene, "focusName") == "page"


def test_reopening_a_buried_overlay_raises_it(qapp, scene):
    show(qapp, scene, "quick")
    show(qapp, scene, "remap")
    show(qapp, scene, "quick")                     # asked for again while buried
    assert call(scene, "topName") == "quick"
    assert z(scene, "quick") > z(scene, "remap")
    assert call(scene, "focusName") == "quickList"


def test_lifted_z_stays_under_toasts_and_resets(qapp, scene):
    show(qapp, scene, "osk")
    show(qapp, scene, "quick")
    assert 90 < z(scene, "quick") <= 94
    hide(qapp, scene, "quick")
    hide(qapp, scene, "osk")
    show(qapp, scene, "quick")
    assert z(scene, "quick") == 60


def test_keyboard_takes_the_remote_back_from_plain_items(qapp, scene):
    """Back must reach the on-screen keyboard even if a non-overlay item grabs focus."""
    show(qapp, scene, "osk")
    assert call(scene, "focusName") == "oskKeys"
    call(scene, "grabPage")
    spin(qapp, 50)
    assert call(scene, "focusName") == "oskKeys"


def test_notifications_sit_above_every_shell_layer():
    """A toast must never be drawn under the launch splash, menus or the safe-mode hint."""
    import re
    z = lambda f: int(re.search(r"^\s*z:\s*(\d+)", (QML_DIR / "Faction" / f).read_text(), re.M).group(1))
    for other in ("LaunchingOverlay.qml", "Keyboard.qml", "Recents.qml", "QuickMenu.qml", "Overlay.qml", "PipWindow.qml"):
        assert z("Toasts.qml") > z(other), other
    assert z("VolumeHud.qml") > z("LaunchingOverlay.qml")
    assert z("Toasts.qml") > 998 - 1   # safe-mode hint in Main.qml is 998
