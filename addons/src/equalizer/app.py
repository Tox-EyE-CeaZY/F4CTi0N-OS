#!/usr/bin/env python3
"""Equalizer for F4CTi0N OS: a 10-band EQ for everything the TV plays, plus the volume leveling
mode. The sound processing is part of the OS (`faction-sound`, src/faction/sound in the OS repo);
this app is its remote-friendly screen.

Remote: Up/Down on the top row picks presets and switches, Down goes to the bands. On the bands,
Left/Right picks a band, Up/Down changes it by 1 dB, OK sets it to 0, Back returns to the top row.
Back on the top row closes the app.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

HERE = Path(__file__).resolve().parent

PRESETS = [   # dB at 31, 62, 125, 250, 500, 1k, 2k, 4k, 8k, 16k Hz
    {"id": "flat", "name": "Flat", "gains": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]},
    {"id": "bass", "name": "Bass boost", "gains": [6, 5, 4, 2, 0, 0, 0, 0, 0, 0]},
    {"id": "treble", "name": "Treble boost", "gains": [0, 0, 0, 0, 0, 0, 1, 3, 5, 6]},
    {"id": "dialog", "name": "Clear dialog", "gains": [-4, -3, -2, 0, 1, 3, 4, 3, 1, 0]},
    {"id": "loudness", "name": "Loudness", "gains": [5, 4, 2, 0, -1, 0, 0, 1, 3, 4]},
    {"id": "small", "name": "Small speakers", "gains": [-6, -3, 2, 3, 1, 0, 1, 2, 1, 0]},
]
FREQS = ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]


def faction_sound(*args: str) -> dict | None:
    exe = shutil.which("faction-sound")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=15)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


class Eq(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        st = faction_sound("status")
        self._available = st is not None
        st = st or {}
        eq = st.get("eq") or {}
        self._enabled = bool(eq.get("enabled"))
        self._gains = [float(g) for g in (eq.get("gains") or [0] * 10)][:10]
        self._preset = eq.get("preset") or "flat"
        self._leveling = st.get("leveling") or "normal"
        self._push = QTimer(self, singleShot=True, interval=180)   # many presses -> one apply
        self._push.timeout.connect(self._apply)
        self._pool = ThreadPoolExecutor(max_workers=1)   # off the UI thread, still in order

    def _get_gains(self):
        return self._gains

    def _get_enabled(self):
        return self._enabled

    def _get_preset(self):
        return self._preset

    def _get_leveling(self):
        return self._leveling

    def _get_available(self):
        return self._available

    gains = Property("QVariantList", _get_gains, notify=changed)
    enabled = Property(bool, _get_enabled, notify=changed)
    preset = Property(str, _get_preset, notify=changed)
    leveling = Property(str, _get_leveling, notify=changed)
    available = Property(bool, _get_available, notify=changed)
    presets = Property("QVariantList", lambda self: PRESETS, constant=True)
    freqs = Property("QVariantList", lambda self: FREQS, constant=True)

    def _apply(self):
        if not self._available:
            return
        args = (["eq", "set", ",".join(f"{g:g}" for g in self._gains)] if self._enabled else ["eq", "off"])
        self._pool.submit(faction_sound, *args, "--preset", self._preset)

    @Slot()
    def toggle(self):
        self._enabled = not self._enabled
        self.changed.emit()
        self._push.start()

    @Slot(str)
    def usePreset(self, pid):
        p = next((p for p in PRESETS if p["id"] == pid), None)
        if p:
            self._gains, self._preset, self._enabled = [float(g) for g in p["gains"]], pid, True
            self.changed.emit()
            self._push.start()

    @Slot(int, float)
    def setGain(self, band, db):
        if 0 <= band < 10:
            g = list(self._gains)
            g[band] = max(-12.0, min(12.0, round(db)))
            if g != self._gains:
                self._gains, self._preset, self._enabled = g, "custom", True
                self.changed.emit()
                self._push.start()

    @Slot()
    def cycleLeveling(self):
        modes = ["normal", "night", "off"]
        self._leveling = modes[(modes.index(self._leveling) + 1) % 3 if self._leveling in modes else 0]
        self.changed.emit()
        if self._available:
            self._pool.submit(faction_sound, "leveling", self._leveling)

    @Slot()
    def flush(self):
        if self._push.isActive():
            self._push.stop()
            self._apply()
        self._pool.shutdown(wait=True)   # the last change lands before the app exits


def main() -> int:
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    app = QGuiApplication(sys.argv)
    app.setApplicationName("Equalizer")
    eq = Eq()
    app.aboutToQuit.connect(eq.flush)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("Eq", eq)
    engine.load(QUrl.fromLocalFile(str(HERE / "Main.qml")))
    if not engine.rootObjects():
        return 1
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
