"""The Equalizer add-on (addons/src/equalizer): valid package, QML loads, remote keys drive faction-sound."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "addons" / "src" / "equalizer"
sys.path.insert(0, str(ROOT / "sdk"))


def test_builds_as_official_native_app(tmp_path):
    from faction_sdk import cli as sdk
    from faction.pkg import detect
    m, errors, warnings = sdk.check_dir(ADDON)
    assert not errors, errors
    assert m.update["tag_prefix"] == "equalizer-v" and m.update["repo"] == "Tox-EyE-CeaZY/F4CTi0N-OS"
    info = detect.inspect_file(sdk.build(ADDON, tmp_path))
    assert info["installable"]


@pytest.fixture
def eqapp(monkeypatch):
    QtGui = pytest.importorskip("PySide6.QtGui")
    app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
    spec = importlib.util.spec_from_file_location("eq_app", ADDON / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    calls = []

    def fake(*args):
        calls.append(list(args))
        return {"leveling": "normal", "eq": {"enabled": False, "preset": "flat", "gains": [0] * 10}}
    monkeypatch.setattr(mod, "faction_sound", fake)
    return app, mod, calls


def test_qml_loads_and_keys_change_bands(eqapp):
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow  # noqa: F401  (registers the window type)
    from PySide6.QtTest import QTest
    app, mod, calls = eqapp
    eq = mod.Eq()
    engine = QQmlApplicationEngine()
    errors = []
    engine.warnings.connect(lambda ws: errors.extend(w.toString() for w in ws))
    engine.rootContext().setContextProperty("Eq", eq)
    engine.load(QUrl.fromLocalFile(str(ADDON / "Main.qml")))
    (win,) = engine.rootObjects()
    win.requestActivate()
    QTest.qWait(50)
    QTest.keyClick(win, Qt.Key_Right)          # Flat -> Bass boost
    QTest.keyClick(win, Qt.Key_Right)
    QTest.keyClick(win, Qt.Key_Return)
    assert eq.property("preset") == "bass" and eq.property("enabled")
    QTest.keyClick(win, Qt.Key_Down)           # into the bands (1k is selected first)
    QTest.keyClick(win, Qt.Key_Up)
    QTest.keyClick(win, Qt.Key_Up)
    assert eq.property("gains")[5] == 2 and eq.property("preset") == "custom"
    eq.flush()
    assert calls[-1] == ["eq", "set", "6,5,4,2,0,2,0,0,0,0", "--preset", "custom"]
    assert not errors, errors
    win.close()


def test_leveling_cycles(eqapp):
    app, mod, calls = eqapp
    eq = mod.Eq()
    eq.cycleLeveling()
    eq.flush()
    assert eq.property("leveling") == "night" and ["leveling", "night"] in calls
