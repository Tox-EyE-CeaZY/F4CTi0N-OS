"""Keys reaching a shell window that Qt doesn't think is active: take the focus back and replay them.

Seen on the MacBook under gamescope: the remote's keys kept arriving at the shell's window (the
Select click still played), but no item reacted, not even Back in a freshly opened menu. Only a
restart cleared it. Qt hands key events to a QQuickWindow's activeFocusItem, and a window that
Qt hasn't activated has none, so every press is dropped. That happens when X moves the keyboard
focus without sending Qt a FocusIn it accepts. One way in: the overlay window (menus over an app)
takes the focus with requestActivate and is then unmapped, so X falls back to the root window.
gamescope later puts the focus back on the shell without Qt reactivating it. Menus that the remote
opens over D-Bus (Home, Input, hold Home) still appeared, because they don't need key focus.

The fix: when a real (spontaneous) key arrives at one of our windows while Qt's focus window is
something else (or nothing), bounce the X input focus (PointerRoot, then that window) so X sends
a fresh FocusIn, which reactivates the window. Then replay the presses that arrived meanwhile.
Nothing is lost and nothing is done twice. Only on xcb (gamescope's Xwayland); a no-op elsewhere.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtQuick import QQuickWindow

log = logging.getLogger("faction.focus")

RETRY_MS = 60          # wait for the FocusIn this long, then check
TRIES = 5              # then give up on this batch (the next press tries again)
MAX_PENDING = 8        # presses kept for replay while recovering


class KeyFocusRescue(QObject):
    def __init__(self, parent=None, refocus=None, focus_window=None):
        super().__init__(parent)
        self._refocus_fn = refocus or self._x_refocus   # tests pass fakes
        self._focus_window = focus_window or QGuiApplication.focusWindow
        self._dpy = None
        self._window = None
        self._pending: list[tuple[int, int, str]] = []  # (key, modifiers, text) presses to replay
        self._swallowed: set[int] = set()               # keys whose release we must swallow too
        self._tries = 0
        self.rescues = 0                                # tests and logs read this
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(RETRY_MS)
        self._timer.timeout.connect(self._check)

    # ---- detection ----
    def eventFilter(self, obj, ev):
        t = ev.type()
        if t not in (QEvent.KeyPress, QEvent.KeyRelease) or not isinstance(obj, QQuickWindow):
            return False
        if not ev.spontaneous():                 # our own replays and test/dev key injection
            return False
        if t == QEvent.KeyRelease:
            if ev.key() in self._swallowed and not ev.isAutoRepeat():
                self._swallowed.discard(ev.key())
                return True
            return False
        if self._focus_window() is obj and self._window is None:
            return False                         # the normal case: Qt delivers it to the focused item
        # (while a recovery runs, later presses queue behind the earlier ones so the order holds)
        if ev.isAutoRepeat():
            return True                          # a held key while recovering: one replayed press is enough
        self._swallowed.add(ev.key())
        if len(self._pending) < MAX_PENDING:
            self._pending.append((ev.key(), int(ev.modifiers().value), ev.text()))
        if self._window is None:
            self._window = obj
            self._tries = 0
            self.rescues += 1
            log.warning("key %s reached %r but Qt's focus window is %r: taking the focus back",
                        hex(ev.key()), obj.title(), getattr(self._focus_window(), "title", lambda: None)())
            self._refocus(obj)
            self._timer.start()
        return True

    # ---- recovery ----
    def _refocus(self, window):
        try:
            self._refocus_fn(window)
        except Exception as e:                   # no X, no python3-xlib: Qt's own request is all we have
            log.warning("X focus bounce failed (%s); asking Qt instead", e)
        window.requestActivate()

    def _x_refocus(self, window):
        if QGuiApplication.platformName() != "xcb":
            return
        from Xlib import X, display              # python3-xlib, in the image
        if self._dpy is None:
            self._dpy = display.Display()
        d = self._dpy
        # Setting the focus to the window it already has makes X send nothing. Going through
        # PointerRoot first makes the second call a real change, with a FocusIn Qt acts on.
        d.set_input_focus(X.PointerRoot, X.RevertToPointerRoot, X.CurrentTime)
        d.set_input_focus(int(window.winId()), X.RevertToParent, X.CurrentTime)
        d.sync()

    def _check(self):
        w = self._window
        if w is None:
            return
        if self._focus_window() is w:
            pending, self._pending = self._pending, []
            log.info("focus back on %r after %d ms; replaying %d key(s)", w.title(),
                     (self._tries + 1) * RETRY_MS, len(pending))
            for key, mods, text in pending:
                for t in (QEvent.KeyPress, QEvent.KeyRelease):
                    QGuiApplication.postEvent(w, QKeyEvent(t, key, _mods(mods), text))
            self._window = None
            return
        self._tries += 1
        if self._tries >= TRIES:
            log.warning("focus didn't come back to %r; dropping %d key(s)", w.title(), len(self._pending))
            self._pending.clear()
            self._window = None
            return
        if self._tries == 2:
            self._refocus(w)                     # one more bounce in case the first raced gamescope
        self._timer.start()


def _mods(value: int):
    from PySide6.QtCore import Qt
    return Qt.KeyboardModifier(value)


def install(app) -> KeyFocusRescue | None:
    """Only under X (gamescope's Xwayland); Wayland and offscreen manage focus themselves."""
    if QGuiApplication.platformName() != "xcb":
        return None
    r = KeyFocusRescue(app)
    app.installEventFilter(r)
    return r

