import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "shell", ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PySide6 = pytest.importorskip("PySide6")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])
    yield app


def spin(app, ms=50, until=None, timeout=3000):
    """Process Qt events for ms, or until until() is true (max timeout)."""
    import time
    from PySide6.QtCore import QEventLoop
    end = time.monotonic() + (timeout if until else ms) / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 20)
        if until and until():
            return True
        time.sleep(0.005)
    return bool(until and until())
