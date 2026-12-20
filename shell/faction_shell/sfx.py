"""UI sound effects: a tick when focus moves, a blip on Select, a lower blip on Back.

Driven from one app-wide key filter plus the window's activeFocusItem, so every button, tile, row and
menu gets sounds without each QML file opting in. Screens that move a cursor without moving focus
(on-screen keyboard, passkey pad) call Sfx.play("move") themselves.

Off when Settings "ui.sounds" is False, while the screen is off, and when QtMultimedia is missing.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import shiboken6
from PySide6.QtCore import QEvent, QObject, QTimer, QUrl, Qt, Slot
from PySide6.QtGui import QWindow
from PySide6.QtQuick import QQuickWindow  # noqa: F401  (so root windows wrap as QQuickWindow)

log = logging.getLogger("faction.sfx")

SOUNDS = ("move", "select", "back")
ARROWS = {Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right, Qt.Key_Tab, Qt.Key_Backtab}
SELECT = {Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select, Qt.Key_Space}
BACK = {Qt.Key_Escape, Qt.Key_Back, Qt.Key_Backspace}
TEXT_ITEMS = ("QQuickTextInput", "QQuickTextEdit")

MOVE_WINDOW = 0.25      # focus change counts as "navigation" this long after an arrow press
MOVE_GAP = 0.035        # hold-to-scroll: at most one tick per 35 ms


class Sfx(QObject):
    def __init__(self, settings, power, sound_dir: Path, parent=None):
        super().__init__(parent)
        self.settings, self.power = settings, power
        self.dir = Path(sound_dir)
        self.volume = 0.45
        self._fx: dict | None = None          # name -> QSoundEffect, built on first use
        self._arrow_at = 0.0
        self._last = {}                       # name -> monotonic time last played
        self._window = None
        self.played: list[str] = []           # tests read this

    # ---- wiring ----
    def attach(self, window):
        """Call once with the QQuickWindow after QML loads."""
        self._window = window
        window.activeFocusItemChanged.connect(self._focus_moved)

    def preload(self):
        self._effects()

    @property
    def enabled(self) -> bool:
        if os.environ.get("FACTION_SFX") == "0":
            return False
        if self.settings.get("ui.sounds") is False:
            return False
        return not getattr(self.power, "screenOff", False)

    # ---- playback ----
    def _effects(self):
        if self._fx is not None:
            return self._fx
        self._fx = {}
        try:
            from PySide6.QtMultimedia import QSoundEffect
        except ImportError as e:                    # no QtMultimedia: stay silent, never break the UI
            log.info("sounds off: %s", e)
            return self._fx
        for name in SOUNDS:
            path = self.dir / f"{name}.wav"
            if not path.is_file():
                continue
            fx = QSoundEffect(self)
            fx.setSource(QUrl.fromLocalFile(str(path)))
            fx.setVolume(self.volume)
            self._fx[name] = fx
        return self._fx

    @Slot(str)
    def play(self, name):
        if not self.enabled:
            return
        now = time.monotonic()
        if name == "move" and now - self._last.get("move", 0) < MOVE_GAP:
            return
        self._last[name] = now
        self.played.append(name)
        log.debug("play %s", name)
        fx = self._effects().get(name)
        if fx is not None:
            fx.stop()
            fx.play()

    # ---- triggers ----
    def _focus_moved(self):
        if time.monotonic() - self._arrow_at < MOVE_WINDOW:
            self.play("move")

    def _spot(self):
        """Where the highlight is: the focused item, plus its currentIndex for lists whose rows don't take
        focus themselves (top bar tabs)."""
        item = self._window.activeFocusItem() if self._window is not None else None
        if item is None:
            return None
        idx = item.property("currentIndex")
        return (shiboken6.getCppPointer(item)[0], idx)

    def _arrow(self):
        self._arrow_at = time.monotonic()
        before = self._spot()
        # the items handle the key after this filter returns; compare once they have
        QTimer.singleShot(0, lambda: self._spot() != before and self.play("move"))

    def _typing(self) -> bool:
        item = self._window.activeFocusItem() if self._window is not None else None
        return bool(item) and item.metaObject().className().startswith(TEXT_ITEMS)

    def eventFilter(self, obj, ev):
        # The same key event is re-sent to every QQuickItem on its way down; count it once, at the window.
        if ev.type() != QEvent.KeyPress or not isinstance(obj, QWindow):
            return False
        k = ev.key()
        if k in ARROWS:
            self._arrow()
            return False
        self._arrow_at = 0.0                  # focus moves caused by Select/Back/opening things aren't "moves"
        if ev.isAutoRepeat():
            return False
        if k in SELECT:
            if not (k == Qt.Key_Space and self._typing()):
                self.play("select")
        elif k in BACK:
            if not (k == Qt.Key_Backspace and self._typing()):
                self.play("back")
        return False
