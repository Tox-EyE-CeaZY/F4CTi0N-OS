"""Grid/list delegates that wrap a Card must be FocusScopes: with a plain Item the delegate
root takes the key focus, so the Card never highlights or gets Select (Apps/Games tabs)."""
import re
from pathlib import Path

QML = Path(__file__).resolve().parents[2] / "shell" / "qml" / "Faction"


def test_card_delegates_are_focus_scopes():
    for f in QML.glob("*.qml"):
        text = f.read_text()
        for m in re.finditer(r"delegate:\s*(\w+)\s*\{", text):
            body = text[m.end():m.end() + 400]
            if re.search(r"\bCard\s*\{", body.split("delegate:")[0]):
                assert m.group(1) == "FocusScope", f"{f.name}: Card delegate is a {m.group(1)}"


def test_centered_last_row_navigation(qapp, tmp_path):
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtQuick import QQuickView
    from PySide6.QtTest import QTest

    view = QQuickView()
    view.engine().addImportPath(str(QML.parent))
    wrapper = tmp_path / "GridTest.qml"
    wrapper.write_text("""import QtQuick
import Faction
Item {
    width: 1920; height: 700
    CenteredGrid {
        columns: 5; cellWidth: 360; cellHeight: 224
        model: 8
        delegate: Item { width: 360; height: 224 }
    }
}
""")
    view.setSource(QUrl.fromLocalFile(str(wrapper)))
    grid = view.rootObject().childItems()[0]
    view.show()
    grid.forceActiveFocus()
    qapp.processEvents()
    try:
        assert grid.rowInset(0) == 0
        assert grid.rowInset(5) == 360
        for start, below, above in [(0, 5, 1), (2, 6, 2), (4, 7, 3)]:
            grid.setProperty("currentIndex", start)
            QTest.keyClick(view, Qt.Key_Down)
            assert grid.property("currentIndex") == below
            QTest.keyClick(view, Qt.Key_Up)
            assert grid.property("currentIndex") == above
    finally:
        view.close()
