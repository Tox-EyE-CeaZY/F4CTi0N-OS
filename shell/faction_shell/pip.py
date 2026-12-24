"""Picture-in-picture for the YouTube app (QML context property `Pip`).

Under gamescope only one app is on screen at a time, so the YouTube window itself can't shrink into
a corner of Home. Instead YouTube keeps playing behind the shell (audio included) and Faction draws
its picture: Chromium's DevTools screencast sends small JPEG frames of the page, and the shell
shows them in a small window over Home. Return = bring the YouTube app forward; Close = pause the
video there (it stays in Open apps).

DevTools comes from `faction-youtube`, which runs Chromium under `faction-devtools-relay`: the
remote-debugging *pipe* relayed to a Unix socket in the user's runtime dir (no network port).
Protocol: JSON messages ended by NUL; browser-level connection, flat sessions per page.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QTimer, Property, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QLocalSocket

log = logging.getLogger("faction.pip")

APP_ID = "builtin:youtube"
FRAME_W, FRAME_H = 640, 360          # screencast size: enough for a 1/4-width window on a 1080p TV
STATE_POLL_MS = 1000

# The playing <video> (YouTube keeps a few around), with its box in CSS pixels for cropping.
VIDEO_JS = """(() => {
  const vs = [...document.querySelectorAll('video')].filter(v => v.readyState > 1 && v.currentTime > 0);
  const v = vs.find(v => !v.paused) || vs[0];
  if (!v) return null;
  const r = v.getBoundingClientRect();
  return {playing: !v.paused && !v.ended, title: (navigator.mediaSession && navigator.mediaSession.metadata
          && navigator.mediaSession.metadata.title) || document.title || '',
          x: r.x, y: r.y, w: r.width, h: r.height, vw: innerWidth, vh: innerHeight};
})()"""
TOGGLE_JS = """(() => { const v = [...document.querySelectorAll('video')].find(v => v.currentTime > 0);
  if (!v) return null; if (v.paused) v.play(); else v.pause(); return !v.paused; })()"""
PLAY_JS = """(() => { const v = [...document.querySelectorAll('video')].find(v => v.currentTime > 0);
  if (v && v.paused) v.play(); return true; })()"""
PAUSE_JS = """(() => { for (const v of document.querySelectorAll('video')) v.pause(); return true; })()"""
# Back: more than a few seconds in, start the video over (true); otherwise false = go to the previous one.
RESTART_JS = """(() => { const v = [...document.querySelectorAll('video')].find(v => v.currentTime > 0);
  if (!v || v.currentTime <= 5) return false; v.currentTime = 0; return true; })()"""
# Previous/next video: the media keys, which YouTube's TV page maps to its own previous/next.
NEXT_KEY = ("MediaTrackNext", 176)
PREV_KEY = ("MediaTrackPrevious", 177)


def socket_path() -> str:
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return str(Path(base) / "faction" / "youtube-devtools.sock")


def video_crop(frame_w: int, frame_h: int, meta: dict | None, info: dict | None) -> QRect | None:
    """The part of a screencast frame that is the video, or None for the whole frame."""
    if not info or not info.get("w") or not info.get("h"):
        return None
    css_w = (meta or {}).get("deviceWidth") or info.get("vw") or 0
    if not css_w:
        return None
    s = frame_w / float(css_w)
    x = max(0, int(info["x"] * s))
    y = max(0, int((info["y"] - (meta or {}).get("offsetTop", 0)) * s))
    w = min(frame_w - x, int(info["w"] * s))
    h = min(frame_h - y, int(info["h"] * s))
    if w < frame_w * 0.3 or h < 16:            # tiny (a preview tile): show the whole page instead
        return None
    if w >= frame_w - 2 and h >= frame_h - 2:
        return None
    return QRect(x, y, w, h)


class DevTools(QObject):
    """Minimal DevTools client over the relay's socket: call(method, params, cb), events."""
    event = Signal(str, "QVariant", str)      # method, params, sessionId
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sock = QLocalSocket(self)
        self._sock.readyRead.connect(self._read)
        self._sock.disconnected.connect(self._gone)
        self._sock.errorOccurred.connect(lambda _e: self._gone())
        self._buf = b""
        self._next = 0
        self._pending: dict[int, object] = {}

    def connect_to(self, path: str) -> bool:
        if self._sock.state() == QLocalSocket.ConnectedState:
            return True
        if not os.path.exists(path):
            return False
        self._sock.connectToServer(path)
        return self._sock.waitForConnected(300)

    @property
    def connected(self) -> bool:
        return self._sock.state() == QLocalSocket.ConnectedState

    def close(self):
        """Hang up after anything still queued (stopScreencast) is written."""
        self._pending.clear()
        if self._sock.state() == QLocalSocket.ConnectedState:
            self._sock.flush()
            self._sock.disconnectFromServer()
        elif self._sock.state() != QLocalSocket.UnconnectedState:
            self._sock.abort()

    def call(self, method: str, params: dict | None = None, session: str = "", cb=None) -> int:
        if not self.connected:
            if cb:
                cb(None, "not connected")
            return 0
        self._next += 1
        msg = {"id": self._next, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        if cb:
            self._pending[self._next] = cb
        self._sock.write(json.dumps(msg).encode() + b"\0")
        return self._next

    def _read(self):
        self._buf += bytes(self._sock.readAll().data())
        while b"\0" in self._buf:
            raw, self._buf = self._buf.split(b"\0", 1)
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            self.dispatch(msg)

    def dispatch(self, msg: dict):
        if "id" in msg:
            cb = self._pending.pop(msg["id"], None)
            if cb:
                err = msg.get("error")
                cb(None if err else msg.get("result", {}), (err or {}).get("message") if err else None)
        elif "method" in msg:
            self.event.emit(msg["method"], msg.get("params", {}), msg.get("sessionId", ""))

    def _gone(self):
        pending, self._pending = self._pending, {}
        self._buf = b""
        for cb in pending.values():
            cb(None, "disconnected")
        self.closed.emit()


class Pip(QObject):
    changed = Signal()
    frameChanged = Signal()
    expandRequested = Signal(str)        # app id to bring forward

    def __init__(self, devtools: DevTools | None = None, path: str | None = None, parent=None):
        super().__init__(parent)
        self._dt = devtools or DevTools(self)
        self._dt.event.connect(self._on_event)
        self._dt.closed.connect(self._lost)
        self._path = path
        self._active = False
        self._starting = False
        self._playing = False
        self._title = ""
        self._session = ""
        self._info: dict | None = None
        self._image = QImage()
        self._seq = 0
        self._poll = QTimer(self)
        self._poll.setInterval(STATE_POLL_MS)
        self._poll.timeout.connect(self._refresh)

    # ---- QML ----
    active = Property(bool, lambda s: s._active, notify=changed)
    playing = Property(bool, lambda s: s._playing, notify=changed)
    title = Property(str, lambda s: s._title, notify=changed)
    frame = Property(int, lambda s: s._seq, notify=frameChanged)     # bumps on every new picture

    def image(self) -> QImage:
        return self._image

    def available(self) -> bool:
        return os.path.exists(self._path or socket_path())

    @Slot()
    def start(self):
        """Home was pressed with YouTube in front: show its video if one is playing."""
        if self._active or self._starting:
            return
        if not self._dt.connect_to(self._path or socket_path()):
            return
        self._starting = True

        def targets(res, err):
            pages = [t for t in (res or {}).get("targetInfos", [])
                     if t.get("type") == "page" and "youtube" in t.get("url", "")] or \
                    [t for t in (res or {}).get("targetInfos", []) if t.get("type") == "page"]
            if err or not pages:
                self._starting = False
                return
            self._dt.call("Target.attachToTarget", {"targetId": pages[0]["targetId"], "flatten": True},
                          cb=attached)

        def attached(res, err):
            self._session = (res or {}).get("sessionId", "")
            if err or not self._session:
                self._starting = False
                return
            self._eval(VIDEO_JS, check)

        def check(info, err):
            self._starting = False
            if err or not info or not info.get("playing"):
                self._detach()           # nothing playing (paused, or still browsing): plain Home
                return
            self._info = info
            self._title = info.get("title", "")
            self._playing = True
            self._active = True
            # the page keeps acting focused behind the shell (some players pause on blur)
            self._dt.call("Emulation.setFocusEmulationEnabled", {"enabled": True}, self._session)
            self._dt.call("Page.startScreencast", {"format": "jpeg", "quality": 70, "maxWidth": FRAME_W,
                                                   "maxHeight": FRAME_H, "everyNthFrame": 1}, self._session)
            self._poll.start()
            self.changed.emit()

        self._dt.call("Target.getTargets", cb=targets)

    @Slot()
    def stop(self):
        """Hide the window; the video keeps doing whatever it was doing."""
        was = self._active
        self._poll.stop()
        if self._session and self._dt.connected:
            self._dt.call("Page.stopScreencast", {}, self._session)
            self._dt.call("Emulation.setFocusEmulationEnabled", {"enabled": False}, self._session)
        self._detach()
        self._active = self._playing = False
        self._image = QImage()
        if was:
            self.changed.emit()
            self.frameChanged.emit()

    @Slot()
    def close(self):
        """Close picture-in-picture: pause the video (YouTube stays open) and hide the window."""
        if self._active and self._session:
            self._eval(PAUSE_JS, lambda _r, _e: None)
        self.stop()

    def set_paused(self, paused: bool) -> bool:
        """Pause/play the picture-in-picture video without hiding it. True if there was one."""
        if not (self._active and self._session):
            return False
        self._eval(PAUSE_JS if paused else PLAY_JS, lambda _r, _e: None)
        self._playing = not paused
        self.changed.emit()
        return True

    @Slot()
    def expand(self):
        """Back to the full-screen video."""
        if not self._active:
            return
        self.stop()
        self.expandRequested.emit(APP_ID)

    @Slot()
    def toggle(self):
        if not self._active:
            return

        def done(playing, err):
            if not err and playing is not None:
                self._playing = bool(playing)
                self.changed.emit()
        self._eval(TOGGLE_JS, done)

    @Slot()
    def next(self):
        """Next video (quick menu, remote's Next)."""
        if self._active and self._session:
            self._key(*NEXT_KEY)

    @Slot()
    def prev(self):
        """Start the video over, or the previous one when it has only just started."""
        if not (self._active and self._session):
            return

        def done(restarted, err):
            if not err and not restarted:
                self._key(*PREV_KEY)
        self._eval(RESTART_JS, done)

    def remote(self, action: str) -> bool:
        """Remote media keys while Faction is in front. True if handled."""
        if not self._active:
            return False
        handler = {"play_pause": self.toggle, "next": self.next, "prev": self.prev}.get(action)
        if handler is None:
            return False
        handler()
        return True

    def demo(self, path: str = ""):
        """Dev/screenshots (--page pip): show the window with a still picture."""
        img = QImage(path) if path else QImage()
        if img.isNull():
            from PySide6.QtGui import QColor, QLinearGradient, QPainter
            img = QImage(FRAME_W, FRAME_H, QImage.Format_RGB32)
            p = QPainter(img)
            g = QLinearGradient(0, 0, FRAME_W, FRAME_H)
            g.setColorAt(0, QColor("#ff5f6d"))
            g.setColorAt(1, QColor("#3a1c71"))
            p.fillRect(img.rect(), g)
            p.end()
        self._image, self._title, self._active, self._playing = img, "Picture-in-picture preview - YouTube", True, True
        self._seq += 1
        self.changed.emit()
        self.frameChanged.emit()

    # ---- internals ----
    def _eval(self, js, cb):
        def done(res, err):
            if err:
                cb(None, err)
                return
            r = (res or {}).get("result", {})
            cb(r.get("value"), (res or {}).get("exceptionDetails", {}).get("text"))
        self._dt.call("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": False},
                      self._session, done)

    def _key(self, key: str, code: int):
        for kind in ("rawKeyDown", "keyUp"):
            self._dt.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": key,
                                                     "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code},
                          self._session)

    def _detach(self):
        if self._session and self._dt.connected:
            self._dt.call("Target.detachFromTarget", {"sessionId": self._session})
        self._session = ""
        self._dt.close()

    def _refresh(self):
        def got(info, err):
            if err or not self._active:
                return
            if info is None:
                return                   # between videos (autoplay): keep the last picture
            self._info = info
            playing, title = bool(info.get("playing")), info.get("title", "") or self._title
            if (playing, title) != (self._playing, self._title):
                self._playing, self._title = playing, title
                self.changed.emit()
        self._eval(VIDEO_JS, got)

    def _on_event(self, method, params, session):
        if method != "Page.screencastFrame" or not self._active or session != self._session:
            return
        self._dt.call("Page.screencastFrameAck", {"sessionId": params.get("sessionId")}, self._session)
        img = QImage.fromData(base64.b64decode(params.get("data", "")), "JPG")
        if img.isNull():
            return
        crop = video_crop(img.width(), img.height(), params.get("metadata"), self._info)
        self._image = img.copy(crop) if crop is not None else img
        self._seq += 1
        self.frameChanged.emit()

    def _lost(self):
        if self._active or self._starting:
            log.info("YouTube closed: picture-in-picture off")
        self._starting = False
        self._session = ""
        if self._active:
            self._poll.stop()
            self._active = self._playing = False
            self._image = QImage()
            self.changed.emit()
            self.frameChanged.emit()


try:
    from PySide6.QtQuick import QQuickImageProvider

    class PipImages(QQuickImageProvider):
        """image://pip/<n>: the latest picture-in-picture frame."""

        def __init__(self, pip: Pip):
            super().__init__(QQuickImageProvider.ImageType.Image)
            self._pip = pip

        def requestImage(self, _id, size, requested):
            img = self._pip.image()
            if img.isNull():
                img = QImage(16, 9, QImage.Format_RGB32)
                img.fill(0)
            return img
except ImportError:      # QtQuick missing (unit tests of the logic only)
    PipImages = None
