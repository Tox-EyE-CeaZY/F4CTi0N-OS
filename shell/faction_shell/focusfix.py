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

Second way in (Check now, Input switcher, a launch that never showed a window): the X input focus
itself ends up on nothing (None/root) or on the hidden overlay window, so no key reaches the shell
at all and the check above never runs. inputd also announces every remote press over D-Bus
(org.faction.Input.Action), which still arrives, so each press also checks where X sends keys. When
nobody valid has them, the focus goes to the window gamescope shows (GAMESCOPE_FOCUSED_WINDOW, the
shell's when that is unset), and if that is the shell, the press is replayed as its key.

Third way (Android launch left running in cage, 2026-12-24): X focus and gamescope's focused window
were the shell, yet no key arrived at all; gamescope was sending the keyboard somewhere else (a
Wayland surface). So when the shell is the window on screen and a remote press announced over D-Bus
never shows up as a key within VERIFY_MS, the shell delivers that press itself, and asks the game
session to put Faction back in front of gamescope's focus list. Never while the game session has an
app in front (2026-12-26: Maven was in the Equalizer, the check misread where keys went, and Home was
pulled over the app mid-press).

A key whose release got lost (2026-12-26, after that): Xwayland kept Right pressed and repeated it
24 times a second until the shell restarted, although no button was down. The highlight ran to the
end of the row and every other press was undone at once. When an arrow, OK or Back keeps repeating
for STUCK_REPEAT_S, the shell asks inputd whether a remote really holds it, and if not it ignores
that key's repeats until a real press or release of it comes in.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtQuick import QQuickWindow

log = logging.getLogger("faction.focus")

RETRY_MS = 60          # wait for the FocusIn this long, then check
TRIES = 5              # then give up on this batch (the next press tries again)
MAX_PENDING = 8        # presses kept for replay while recovering

VERIFY_MS = 400        # a remote press announced over D-Bus should arrive as a key within this
LATE_KEY_S = 1.0       # a real key this late after we delivered its press ourselves is that press: drop it
LOST_HOOK_GAP_S = 5.0  # at most one "put Faction back in front" per this many seconds
STUCK_REPEAT_S = 1.0   # an arrow/OK/Back repeating this long: ask inputd whether it is really held
REPEAT_GAP_S = 0.5     # repeats further apart than this are a new hold

# remote actions (org.faction.Input.Action) that are plain keys in the shell, for replay
ACTION_KEYS = {"up": Qt.Key_Up, "down": Qt.Key_Down, "left": Qt.Key_Left, "right": Qt.Key_Right,
               "select": Qt.Key_Return, "back": Qt.Key_Escape}
# keys that stand for the same press (the remote may send Enter or Select, Escape or Back)
_SAME = {int(a): {int(b) for b in grp} for grp in (
    {Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select}, {Qt.Key_Escape, Qt.Key_Back}) for a in grp}

# any of these arriving counts as that action's key having reached us
ACTION_SEEN = {"up": {Qt.Key_Up}, "down": {Qt.Key_Down}, "left": {Qt.Key_Left}, "right": {Qt.Key_Right},
               "select": {Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select, Qt.Key_Space},
               "back": {Qt.Key_Escape, Qt.Key_Back, Qt.Key_Backspace}}
# key -> the inputd action that holds it (for the stuck-key check)
KEY_ACTION = {int(k): a for a, ks in ACTION_SEEN.items() for k in ks if k != Qt.Key_Backspace}


class KeyFocusRescue(QObject):
    def __init__(self, parent=None, refocus=None, focus_window=None, main=None, overlay=None, x_state=None,
                 bounce=None):
        super().__init__(parent)
        self._refocus_fn = refocus or self._x_refocus   # tests pass fakes
        self._main, self._overlay = main, overlay       # the shell's two windows (for the D-Bus check)
        self._x_state_fn = x_state or self._x_state
        self._bounce_fn = bounce or self._x_bounce
        self._seen: dict[int, float] = {}               # Qt key -> when a real press last reached us
        self._on_lost = None                            # callback: keys go elsewhere, fix gamescope's focus
        self._lost_at = -1e9
        self._mouse = False                             # inputd's mouse mode (arrows move a cursor)
        self._delivered: list[tuple[int, float]] = []   # presses we delivered for keys that never came
        self._app_in_front = lambda: False              # the game session has an app on screen
        self._held = None                               # held(cb): cb(list of actions inputd holds)
        self._repeat: dict[int, list[float]] = {}       # key -> [first repeat, last repeat]
        self._asked: set[int] = set()                   # keys we asked inputd about
        self._stuck: set[int] = set()                   # keys whose repeats we drop (release lost)
        self.clock = time.monotonic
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
        if self._stuck_filter(t, ev):
            return True
        if t == QEvent.KeyPress:
            now = self.clock()
            self._seen[int(ev.key())] = now
            if not ev.isAutoRepeat() and self._take_delivered(int(ev.key()), now):
                # the real key finally arrived for a press we already delivered: don't do it twice
                log.info("late key %s after our own delivery: dropped", hex(ev.key()))
                self._swallowed.add(ev.key())
                return True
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

    # ---- a key the display server thinks is still down ----
    def _stuck_filter(self, t, ev) -> bool:
        """True: drop this event (a repeat of a key nobody holds)."""
        key = int(ev.key())
        action = KEY_ACTION.get(key)
        if action is None:
            return False
        if t == QEvent.KeyRelease and not ev.isAutoRepeat() or t == QEvent.KeyPress and not ev.isAutoRepeat():
            if key in self._stuck:
                log.info("key %s: real %s, no longer ignoring it", hex(key),
                         "release" if t == QEvent.KeyRelease else "press")
            self._stuck.discard(key)
            self._asked.discard(key)
            self._repeat.pop(key, None)
            return False
        if t != QEvent.KeyPress:
            return key in self._stuck            # a repeat's release
        if key in self._stuck:
            return True
        now = self.clock()
        r = self._repeat.get(key)
        if r is None or now - r[1] > REPEAT_GAP_S:
            r = self._repeat[key] = [now, now]
            self._asked.discard(key)
        r[1] = now
        if now - r[0] >= STUCK_REPEAT_S and key not in self._asked and self._held is not None:
            self._asked.add(key)
            started = r[0]

            def answer(held, key=key, action=action, started=started):
                r2 = self._repeat.get(key)
                if held is None or action in held or r2 is None or r2[0] != started:
                    return                       # really held, no answer, or that hold already ended
                log.warning("key %s keeps repeating but no remote holds %r: its release was lost; "
                            "ignoring its repeats", hex(key), action)
                self._stuck.add(key)
            try:
                self._held(answer)
            except Exception as e:
                log.debug("inputd Held failed: %s", e)
        return False

    def attach(self, main, overlay, bus=None, on_lost=None, app_in_front=None):
        """After QML loads: the shell's windows, the bus whose remote actions trigger the X check,
        on_lost(): called when keys go somewhere else although the shell is on screen, and
        app_in_front(): True while the game session shows an app (then keys are its business)."""
        self._main, self._overlay = main, overlay
        self._on_lost = on_lost
        if app_in_front is not None:
            self._app_in_front = app_in_front
        if bus is not None:
            bus.factionSignal.connect(self.on_bus_signal)
            self._held = lambda cb: bus.call(
                "Input", "Held", cb=lambda res, err: cb(None if err else [str(a) for a in (res or [])]))

    def _front(self) -> bool:
        try:
            return bool(self._app_in_front())
        except Exception:
            return False

    # ---- the X focus itself lost (no key reaches us at all) ----
    def on_bus_signal(self, comp, member, args):
        """Connected to Bus.factionSignal (queued to this thread)."""
        if comp == "Input" and member == "MouseModeChanged" and args:
            self._mouse = bool(args[0])          # OK is a mouse click then, not a key: nothing to verify
        elif comp == "Input" and member == "Action" and args:
            self.on_remote_action(str(args[0]))

    def on_remote_action(self, action: str) -> bool:
        """A remote press, as inputd announced it. True when the X focus had to be fixed."""
        main = self._main
        if main is None or self._window is not None or self._front():
            return False                         # an app is on screen: the keys are its business
        try:
            focus, shown = self._x_state_fn()
        except Exception as e:                   # no X connection: nothing to check
            log.debug("X state unavailable: %s", e)
            return False
        ours = {int(main.winId())}
        ov = self._overlay
        ov_id = int(ov.winId()) if ov is not None else 0
        if ov_id and ov.isVisible() and ov.property("hasKeys"):
            ours.add(ov_id)                      # a menu over an app: the overlay should have the keys
        if focus in ours:
            # keys should reach us (a deaf window is the key filter's job); make sure this one does
            if action in ACTION_KEYS and not self._mouse and (not shown or shown in ours):
                t0 = self.clock()
                target = ov if focus == ov_id else main
                QTimer.singleShot(VERIFY_MS, lambda: self._verify(action, t0, target))
            return False
        if focus and focus != ov_id:
            return False                         # another app has the keys (it's on screen): fine
        target = shown if shown and shown != ov_id else int(main.winId())
        self.rescues += 1
        log.warning("remote %r pressed but X sends keys to %s: giving them to %s", action,
                    hex(focus) if focus else "nothing", hex(target))
        if target != int(main.winId()):
            self._safe_bounce(target)
            return True
        key = ACTION_KEYS.get(action)
        if key is not None:
            self._pending.append((int(key), 0, "\r" if action == "select" else ""))
        self._window = main
        self._tries = 0
        self._refocus(main)
        self._timer.start()
        return True

    def _verify(self, action: str, t0: float, target) -> bool:
        """VERIFY_MS after a remote press: did its key arrive? If not, deliver it ourselves."""
        seen = max((self._seen.get(int(k), -1e9) for k in ACTION_SEEN[action]), default=-1e9)
        if seen >= t0 - 0.5 or self._window is not None or self._front():
            return False
        self.rescues += 1
        log.warning("remote %r never arrived as a key: delivering it to %r directly", action, target.title())
        now = self.clock()
        if self._on_lost is not None and now - self._lost_at >= LOST_HOOK_GAP_S:
            self._lost_at = now
            try:
                self._on_lost()
            except Exception as e:
                log.warning("couldn't put Faction back in front: %s", e)
        self._pending.append((int(ACTION_KEYS[action]), 0, "\r" if action == "select" else ""))
        self._delivered.append((int(ACTION_KEYS[action]), now))
        self._window = target
        self._tries = 0
        if self._focus_window() is not target:
            self._refocus(target)
        self._check()                            # replays now if the window is active, else retries
        return True

    def _take_delivered(self, key: int, now: float) -> bool:
        """True (and forget it) when we delivered this key ourselves in the last LATE_KEY_S."""
        self._delivered = [(k, t) for k, t in self._delivered if now - t < LATE_KEY_S]
        for i, (k, _t) in enumerate(self._delivered):
            if k == key or (key in _SAME and k in _SAME[key]):
                del self._delivered[i]
                return True
        return False

    def _safe_bounce(self, wid):
        try:
            self._bounce_fn(wid)
        except Exception as e:
            log.warning("X focus bounce failed: %s", e)

    def _display(self):
        from Xlib import display              # python3-xlib, in the image
        if self._dpy is None:
            self._dpy = display.Display()
        return self._dpy

    def _x_state(self):
        """(window with the X input focus or 0 for none/root, GAMESCOPE_FOCUSED_WINDOW or 0)."""
        if QGuiApplication.platformName() != "xcb":
            raise RuntimeError("not X")
        from Xlib import X
        d = self._display()
        root = d.screen().root
        f = d.get_input_focus().focus
        focus = 0 if isinstance(f, int) else int(f.id)
        if focus == int(root.id):
            focus = 0
        prop = root.get_full_property(d.intern_atom("GAMESCOPE_FOCUSED_WINDOW"), X.AnyPropertyType)
        shown = int(prop.value[0]) if prop is not None and len(prop.value) else 0
        return focus, shown

    def _x_bounce(self, wid: int):
        from Xlib import X
        d = self._display()
        # Setting the focus to the window it already has makes X send nothing. Going through
        # PointerRoot first makes the second call a real change, with a FocusIn Qt acts on.
        d.set_input_focus(X.PointerRoot, X.RevertToPointerRoot, X.CurrentTime)
        d.set_input_focus(wid, X.RevertToParent, X.CurrentTime)
        d.sync()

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
        self._x_bounce(int(window.winId()))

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
    """Only under X (gamescope's Xwayland); Wayland and offscreen manage focus themselves.
    Call attach() once the windows exist."""
    if QGuiApplication.platformName() != "xcb":
        return None
    r = KeyFocusRescue(app)
    app.installEventFilter(r)
    return r

