"""In-shell music player + control of videos playing in mpv (QML context property `Player`).

Music plays inside F4CTi0N: a windowless `mpv --idle` child of the shell (any codec, gapless,
stops when the shell exits) driven over its JSON IPC socket. Nothing is put in front of the
shell, so the Now Playing screen, the top-bar status and the quick menu can pause it.

Videos still need a window, so they open in a full-screen mpv like before, but with an IPC socket
too: the same controls (and the remote's play/pause, which mpv itself is told to ignore so it
doesn't toggle twice) drive whichever is current, the video first.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot, Property, QProcess, QTimer
from PySide6.QtNetwork import QLocalSocket

log = logging.getLogger("faction.player")

WEB_SEEK_MIN_S = 0.5

ART_NAMES = ("cover", "folder", "front", "album", "albumart", "albumartsmall")
ART_EXTS = (".jpg", ".jpeg", ".png", ".webp")
DEBOUNCE_S = 0.35            # the remote's key and its D-Bus action arrive together: act once

# mpv's own key bindings for videos. Remote keys reach mpv as keys; play/pause/next/prev are handled
# by Player over IPC (from the D-Bus action) so mpv must ignore them or they would toggle twice.
# Volume keys set the system volume (shell Volume HUD), never mpv's own (same as the shipped input.conf).
VIDEO_INPUT_CONF = """\
VOLUME_UP ignore
VOLUME_DOWN ignore
MUTE ignore
PLAYPAUSE ignore
PLAY ignore
PAUSE ignore
PLAYONLY ignore
PAUSEONLY ignore
NEXT ignore
PREV ignore
STOP quit
ESC quit
BS quit
ENTER cycle pause
KP_ENTER cycle pause
LEFT seek -10
RIGHT seek 10
UP seek 60
DOWN seek -60
"""


def runtime_dir() -> Path:
    d = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "faction"
    d.mkdir(parents=True, exist_ok=True)
    return d


def video_input_conf() -> str:
    p = runtime_dir() / "mpv-video-input.conf"
    try:
        if not p.exists() or p.read_text() != VIDEO_INPUT_CONF:
            p.write_text(VIDEO_INPUT_CONF)
    except OSError:
        log.warning("can't write %s", p)
    return str(p)


def video_ipc_path() -> str:
    return str(runtime_dir() / "player-video.sock")


def find_art(path: str) -> str:
    """Album art next to the file (cover.jpg, folder.png, ...): '' if none."""
    d = Path(path).parent
    try:
        names = {e.name.lower(): e.name for e in os.scandir(d) if e.is_file()}
    except OSError:
        return ""
    for n in ART_NAMES:
        for ext in ART_EXTS:
            if n + ext in names:
                return str(d / names[n + ext])
    return ""


def embedded_art(path: str, cache: Path) -> str:
    """Extract embedded cover art with ffmpeg into cache. '' if none or no ffmpeg."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return ""
    out = cache / (hashlib.sha1(path.encode()).hexdigest()[:20] + ".jpg")
    if out.exists():
        return str(out) if out.stat().st_size else ""
    cache.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run([ff, "-v", "error", "-y", "-i", path, "-an", "-frames:v", "1", "-vf", "scale=600:-1",
                        str(out)], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if not out.exists():
        out.write_bytes(b"")            # remember "no art" so it isn't re-tried every play
        return ""
    return str(out) if out.stat().st_size else ""


def shuffle_order(n: int, first: int, rng=random) -> list[int]:
    rest = [i for i in range(n) if i != first]
    rng.shuffle(rest)
    return [first] + rest


class MpvConn(QObject):
    """One mpv JSON IPC connection (QLocalSocket = no threads). Retries until mpv opens the socket."""
    prop = Signal(str, object)
    event = Signal(str, "QVariantMap")
    up = Signal()
    down = Signal()

    OBSERVE = ("pause", "time-pos", "duration", "metadata", "media-title", "idle-active", "volume")

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        self.sock = QLocalSocket(self)
        self.sock.readyRead.connect(self._read)
        self.sock.connected.connect(self._connected)
        self.sock.disconnected.connect(self._disconnected)
        self.sock.errorOccurred.connect(lambda _e: self._retry())
        self._buf = b""
        self._deadline = 0.0
        self.ok = False
        self._retry_t = QTimer(self, singleShot=True, interval=300)
        self._retry_t.timeout.connect(self._try)

    def open(self, wait_s: float = 30):
        self._deadline = time.monotonic() + wait_s
        self._try()

    def close(self):
        self._deadline = 0
        self._retry_t.stop()
        self.sock.abort()

    def _try(self):
        if self.sock.state() == QLocalSocket.UnconnectedState:
            self.sock.connectToServer(self.path)

    def _retry(self):
        if self.ok:
            return
        if time.monotonic() < self._deadline:
            self._retry_t.start()
        else:
            log.info("mpv IPC %s not reachable", self.path)

    def _connected(self):
        self.ok = True
        for i, p in enumerate(self.OBSERVE, 1):
            self.send("observe_property", i, p)
        self.up.emit()

    def _disconnected(self):
        if self.ok:
            self.ok = False
            self.down.emit()

    def send(self, *cmd):
        if self.sock.state() == QLocalSocket.ConnectedState:
            self.sock.write(json.dumps({"command": list(cmd)}).encode() + b"\n")
            self.sock.flush()

    def _read(self):
        self._buf += bytes(self.sock.readAll().data())
        *lines, self._buf = self._buf.split(b"\n")
        for ln in lines:
            try:
                m = json.loads(ln)
            except ValueError:
                continue
            ev = m.get("event")
            if ev == "property-change":
                self.prop.emit(m.get("name", ""), m.get("data"))
            elif ev:
                self.event.emit(ev, m)


class Player(QObject):
    changed = Signal()               # track / state
    positionChanged = Signal()
    queueChanged = Signal()
    openRequested = Signal()         # show the Now Playing screen
    toast = Signal(str, str, str)
    _artFound = Signal(str, str)     # path, art (from the art thread)
    mpv_extra: list[str] = []        # tests: ["--ao=null"]

    def __init__(self, mock: bool = False, parent=None):
        super().__init__(parent)
        self._mock = mock
        self._queue: list[dict] = []
        self._order: list[int] = []      # play order (indexes into _queue)
        self._pos_in_order = -1
        self._shuffle = False
        self._repeat = "off"             # off | all | one
        self._paused = True
        self._time = 0.0
        self._dur = 0.0
        self._meta: dict = {}
        self._art = ""
        self._video: dict | None = None  # {title, path} while a video's mpv is connected
        self._vstate = {"pause": False, "time": 0.0, "dur": 0.0, "title": ""}
        self._last: dict[str, float] = {}
        self._proc: QProcess | None = None
        self._audio: MpvConn | None = None
        self._vconn: MpvConn | None = None
        self._loading = False
        self._art_cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "faction" / "art"
        self._artFound.connect(self._set_art)
        self._tick = QTimer(self, interval=500)
        self._tick.timeout.connect(self._mock_tick)
        self._ext: dict | None = None    # something else playing on the session bus (browser, YouTube)
        self._mpris = None
        if not mock and os.environ.get("FACTION_NO_MPRIS") != "1":
            from .mpris import MprisWatcher
            self._mpris = MprisWatcher(self)
            self._mpris.changed.connect(self._ext_changed)
            self._mpris.start()
        self._pos_dirty = False
        self._pos_t = QTimer(self, interval=250)
        self._pos_t.timeout.connect(self._flush_pos)
        self._pos_t.start()

    # ---- properties ----
    def _cur(self) -> dict:
        if 0 <= self._pos_in_order < len(self._order):
            return self._queue[self._order[self._pos_in_order]]
        return {}

    def _web(self) -> dict | None:
        """The browser's media, while nothing of ours is loaded (our own player always wins)."""
        return None if (self._video or self._cur()) else self._ext

    @Property(bool, notify=changed)
    def active(self):
        return bool(self._video) or bool(self._cur()) or bool(self._ext)

    @Property(str, notify=changed)
    def kind(self):
        return "video" if self._video else ("audio" if self._cur() else ("web" if self._ext else ""))

    @Property(bool, notify=changed)
    def playing(self):
        if self._video:
            return not self._vstate["pause"]
        if self._web():
            return self._ext["status"] == "Playing"
        return bool(self._cur()) and not self._paused

    @Property(str, notify=changed)
    def title(self):
        if self._video:
            return self._vstate["title"] or self._video.get("title", "")
        if self._web():
            return self._ext["title"] or "Browser"
        m = self._meta
        return m.get("title") or self._cur().get("title") or Path(self._cur().get("path", "")).stem

    @Property(str, notify=changed)
    def artist(self):
        if self._video:
            return "Video"
        if self._web():
            return self._ext["artist"]
        m = self._meta
        return m.get("artist") or m.get("album_artist") or ""

    @Property(str, notify=changed)
    def album(self):
        if self._web():
            return self._ext["album"]
        return "" if self._video else (self._meta.get("album") or "")

    @Property(str, notify=changed)
    def art(self):
        if self._video:
            return self._video.get("thumb", "")
        if self._web():
            return self._ext["art"] if self._ext["art"].startswith(("http://", "https://", "file://", "data:")) else ""
        return self._art

    @Property(float, notify=positionChanged)
    def position(self):
        if self._web():
            return self._ext["position"]
        return self._vstate["time"] if self._video else self._time

    @Property(float, notify=positionChanged)
    def duration(self):
        if self._video:
            return self._vstate["dur"]
        if self._web():
            return self._ext["length"]
        return self._dur or float(self._cur().get("duration") or 0)

    @Property("QVariantList", notify=queueChanged)
    def queue(self):
        return [self._queue[i] for i in self._order]

    @Property(int, notify=queueChanged)
    def index(self):
        return self._pos_in_order

    @Property(bool, notify=queueChanged)
    def shuffle(self):
        return self._shuffle

    @Property(str, notify=queueChanged)
    def repeat(self):
        return self._repeat

    @Property(bool, notify=queueChanged)
    def hasNext(self):
        if self._web():
            return self._ext["can_next"]
        return not self._video and (self._pos_in_order < len(self._order) - 1 or
                                    (self._repeat == "all" and len(self._order) > 0))

    @Property(bool, notify=queueChanged)
    def hasPrev(self):
        if self._web():
            return self._ext["can_prev"]
        return not self._video and bool(self._cur())

    # ---- web media (MPRIS) ----
    def _ext_changed(self, state):
        old, self._ext = self._ext, state
        shown = lambda s: s and {k: v for k, v in s.items() if k != "position"}
        if shown(old) != shown(state):
            self.changed.emit()
            self.queueChanged.emit()
        self.positionChanged.emit()

    def _web_control(self, method, *args):
        if self._mpris:
            self._mpris.control(method, *args)

    # ---- control ----
    def _debounced(self, what: str) -> bool:
        now = time.monotonic()
        if now - self._last.get(what, -1e9) < DEBOUNCE_S:
            return True
        self._last[what] = now
        return False

    @Slot("QVariantList", int)
    def playQueue(self, items, start=0):
        items = [dict(i) for i in (items or []) if i and i.get("path")]
        if not items:
            return
        start = max(0, min(int(start), len(items) - 1))
        self._queue = items
        self._order = shuffle_order(len(items), start) if self._shuffle else list(range(len(items)))
        self._pos_in_order = 0 if self._shuffle else start
        self.queueChanged.emit()
        self._load()
        self.openRequested.emit()

    @Slot("QVariantMap")
    def playItem(self, item):
        self.playQueue([item], 0)

    @Slot(int)
    def jump(self, i):
        if 0 <= i < len(self._order):
            self._pos_in_order = i
            self.queueChanged.emit()
            self._load()

    @Slot()
    def toggle(self):
        if self._debounced("toggle"):
            return
        self.setPaused(self.playing)

    @Slot(bool)
    def setPaused(self, paused):
        if self._web():
            self._ext["status"] = "Paused" if paused else "Playing"
            self._web_control("Pause" if paused else "Play")
            self.changed.emit()
            return
        if self._video:
            if self._vconn:
                self._vconn.send("set_property", "pause", bool(paused))
            self._vstate["pause"] = bool(paused)
            self.changed.emit()
            return
        if not self._cur():
            return
        if not paused and self._pos_in_order >= 0 and self._ended:
            self._load()                    # play again after the queue ran out
            return
        self._paused = bool(paused)
        if self._audio:
            self._audio.send("set_property", "pause", self._paused)
        if self._mock and not self._paused:
            self._tick.start()
        else:
            self._tick.stop()
        self.changed.emit()

    # ---- "Still watching?" (Power) ----
    def pause_all(self) -> dict:
        """Pause everything that is playing: our own video/music and every web player (browser,
        YouTube app), not only the one Now Playing shows. Returns what to resume_all() afterwards."""
        token = {"own": False, "web": []}
        if self._video and not self._vstate["pause"]:
            token["own"] = True
        elif self._cur() and not self._paused:
            token["own"] = True
        if token["own"]:
            if self._video:
                if self._vconn:
                    self._vconn.send("set_property", "pause", True)
                self._vstate["pause"] = True
            else:
                self._paused = True
                if self._audio:
                    self._audio.send("set_property", "pause", True)
                self._tick.stop()
        if self._mpris:
            token["web"] = self._mpris.playing_names()
            for name in token["web"]:
                self._mpris.control_player(name, "Pause")
        if self._ext and self._ext.get("name") in token["web"]:
            self._ext["status"] = "Paused"
        self.changed.emit()
        return token

    def resume_all(self, token: dict | None):
        """Play again exactly what pause_all() paused (nothing the user paused themselves)."""
        if not token:
            return
        if token.get("own"):
            if self._video:
                if self._vconn:
                    self._vconn.send("set_property", "pause", False)
                self._vstate["pause"] = False
            elif self._cur():
                self._paused = False
                if self._audio:
                    self._audio.send("set_property", "pause", False)
                if self._mock:
                    self._tick.start()
        for name in token.get("web") or []:
            if self._mpris:
                self._mpris.control_player(name, "Play")
            if self._ext and self._ext.get("name") == name:
                self._ext["status"] = "Playing"
        self.changed.emit()

    @Slot()
    def next(self):
        if self._debounced("next") or self._video:
            return
        if self._web():
            if self._ext["can_next"]:
                self._web_control("Next")
            return
        self._advance(user=True)

    @Slot()
    def prev(self):
        if self._debounced("prev") or self._video:
            return
        if self._web():
            if self._ext["can_prev"]:
                self._web_control("Previous")
            return
        if not self._cur():
            return
        if self.position > 4 or self._pos_in_order == 0:
            self.seekTo(0)
            return
        self._pos_in_order -= 1
        self.queueChanged.emit()
        self._load()

    @Slot(float)
    def seek(self, delta):
        self.seekTo(max(0.0, self.position + delta))

    @Slot(float)
    def seekTo(self, t):
        t = max(0.0, float(t))
        if self._web():
            if self._ext["can_seek"] and abs(t - self._ext["position"]) >= WEB_SEEK_MIN_S:
                self._web_control("Seek", int((t - self._ext["position"]) * 1_000_000))
                self._ext["position"] = t
                self.positionChanged.emit()
            return
        if self.duration:
            t = min(t, max(0.0, self.duration - 0.5))
        conn = self._vconn if self._video else self._audio
        if conn:
            conn.send("seek", t, "absolute")
        if self._video:
            self._vstate["time"] = t
        else:
            self._time = t
        self.positionChanged.emit()

    @Slot()
    def stop(self):
        """Stop and forget the queue (the top-bar status goes away). A video's mpv is closed."""
        if self._web():
            self._web_control("Pause")     # the page stays; pausing is all a browser lets us do
            return
        if self._video and self._vconn:
            self._vconn.send("quit")
            return
        if self._audio:
            self._audio.send("stop")
        self._tick.stop()
        self._queue, self._order, self._pos_in_order = [], [], -1
        self._paused, self._time, self._dur, self._meta, self._art = True, 0.0, 0.0, {}, ""
        self.queueChanged.emit()
        self.changed.emit()
        self.positionChanged.emit()

    @Slot()
    def toggleShuffle(self):
        cur = self._order[self._pos_in_order] if self._cur() else 0
        self._shuffle = not self._shuffle
        if self._queue:
            if self._shuffle:
                self._order = shuffle_order(len(self._queue), cur)
                self._pos_in_order = 0
            else:
                self._order = list(range(len(self._queue)))
                self._pos_in_order = cur
        self.queueChanged.emit()

    @Slot()
    def cycleRepeat(self):
        self._repeat = {"off": "all", "all": "one", "one": "off"}[self._repeat]
        self.queueChanged.emit()

    @Slot(str)
    def remote(self, action):
        """play_pause / next / prev from the remote (D-Bus) or a media key."""
        if not self.active:
            return
        if action == "play_pause":
            self.toggle()
        elif action == "next":
            self.next()
        elif action == "prev":
            self.prev()

    # ---- audio engine ----
    _ended = False

    def _advance(self, user=False):
        if self._repeat == "one" and not user:
            self._load()
            return
        if self._pos_in_order < len(self._order) - 1:
            self._pos_in_order += 1
        elif self._repeat == "all" and self._order:
            if self._shuffle:
                random.shuffle(self._order)     # a fresh order for the next lap
            self._pos_in_order = 0
        else:
            # end of the queue: stay on the last track, paused at its start
            self._ended = True
            self._paused = True
            self._time = 0.0
            self._tick.stop()
            self.changed.emit()
            self.positionChanged.emit()
            return
        self.queueChanged.emit()
        self._load()

    def _load(self):
        it = self._cur()
        if not it:
            return
        self._ended = False
        self._paused = False
        self._time, self._dur, self._meta = 0.0, float(it.get("duration") or 0), {}
        self._art = it.get("thumb") or ""
        self._find_art(it.get("path", ""))
        self.changed.emit()
        self.positionChanged.emit()
        if self._mock:
            self._dur = self._dur or 214.0
            self._meta = {"title": it.get("title", ""), "artist": "Faction Sessions", "album": "Demo"}
            self._tick.start()
            self.changed.emit()
            return
        if not self._ensure_audio():
            return
        self._loading = True
        self._audio.send("loadfile", it["path"], "replace")
        self._audio.send("set_property", "pause", False)

    def _ensure_audio(self) -> bool:
        if self._proc and self._proc.state() != QProcess.NotRunning and self._audio:
            return True
        exe = shutil.which("mpv")
        if not exe:
            self.toast.emit("Can't play", "mpv is not installed", "warning")
            return False
        sock = str(runtime_dir() / "player-audio.sock")
        try:
            os.unlink(sock)
        except OSError:
            pass
        self._proc = QProcess(self)
        self._proc.setProgram(exe)
        self._proc.setArguments(["--idle=yes", "--no-video", "--no-terminal", "--audio-display=no",
                                 "--input-default-bindings=no", "--gapless-audio=weak",
                                 "--title=F4CTi0N Music", f"--input-ipc-server={sock}", *self.mpv_extra])
        self._proc.finished.connect(self._audio_died)
        self._proc.start()
        if self._audio:
            self._audio.close()
            self._audio.deleteLater()
        self._audio = MpvConn(sock, self)
        self._audio.prop.connect(self._audio_prop)
        self._audio.event.connect(self._audio_event)
        # commands sent before the socket is up are replayed when it connects
        self._audio.up.connect(self._replay)
        self._audio.open(wait_s=10)
        return True

    def _replay(self):
        it = self._cur()
        if it and not self._ended:
            self._loading = True
            self._audio.send("loadfile", it["path"], "replace")
            self._audio.send("set_property", "pause", self._paused)

    def _audio_died(self, *_):
        log.warning("music mpv exited")
        if self._audio:
            self._audio.close()
        self._audio = None
        self._proc = None
        if self._cur():
            self._paused = True
            self.changed.emit()

    def _audio_prop(self, name, val):
        if name == "time-pos":
            if val is not None:
                self._time = float(val)
                self._pos_dirty = True
        elif name == "duration":
            if val:
                self._dur = float(val)
                self._pos_dirty = True
        elif name == "pause":
            if val is not None and not self._loading:
                self._paused = bool(val)
                self.changed.emit()
        elif name == "metadata":
            m = {str(k).lower(): v for k, v in (val or {}).items()}
            self._meta = {k: m.get(k, "") for k in ("title", "artist", "album_artist", "album")}
            self.changed.emit()

    def _audio_event(self, ev, msg):
        if ev == "file-loaded":
            self._loading = False
        elif ev == "end-file":
            reason = msg.get("reason")
            if reason == "eof":
                self._advance()
            elif reason == "error":
                self._loading = False
                self.toast.emit("Can't play", self.title or "That file", "warning")
                self._advance()

    def _mock_tick(self):
        if self._paused or self._video:
            return
        self._time += 0.5
        if self._dur and self._time >= self._dur:
            self._advance()
        self._pos_dirty = True

    def _flush_pos(self):
        if self._pos_dirty:
            self._pos_dirty = False
            self.positionChanged.emit()

    # ---- art ----
    def _find_art(self, path):
        if not path or self._art:
            return
        art = find_art(path)
        if art:
            self._art = art
            return
        if self._mock:
            return
        threading.Thread(target=lambda: self._artFound.emit(path, embedded_art(path, self._art_cache)),
                         daemon=True).start()

    def _set_art(self, path, art):
        if art and self._cur().get("path") == path:
            self._art = art
            self.changed.emit()

    # ---- videos (separate full-screen mpv) ----
    def attachVideo(self, sock: str, item: dict):
        """A video mpv was started with --input-ipc-server=sock: follow and control it."""
        if self._cur() and not self._paused:
            self.setPaused(True)            # one thing plays at a time
        if self._vconn:
            self._vconn.close()
            self._vconn.deleteLater()
        self._video = {"title": item.get("title") or Path(item.get("path", "")).stem,
                       "path": item.get("path", ""), "thumb": item.get("thumb", "")}
        self._vstate = {"pause": False, "time": 0.0, "dur": float(item.get("duration") or 0), "title": ""}
        if self._mock:
            self.changed.emit()
            return
        self._vconn = MpvConn(sock, self)
        self._vconn.prop.connect(self._video_prop)
        self._vconn.down.connect(self._video_gone)
        self._vconn.open(wait_s=45)          # gamescope launches can be slow
        self.changed.emit()
        self.queueChanged.emit()

    def _video_prop(self, name, val):
        if name == "time-pos" and val is not None:
            self._vstate["time"] = float(val)
            self._pos_dirty = True
        elif name == "duration" and val:
            self._vstate["dur"] = float(val)
            self._pos_dirty = True
        elif name == "pause" and val is not None:
            self._vstate["pause"] = bool(val)
            self.changed.emit()
        elif name == "media-title" and val:
            self._vstate["title"] = str(val)
            self.changed.emit()

    def _video_gone(self):
        self._video = None
        self._vconn = None
        self.changed.emit()
        self.queueChanged.emit()
        self.positionChanged.emit()

    @Slot()
    def shutdown(self):
        if self._mpris:
            self._mpris.stop()
        proc = self._proc
        if proc and proc.state() != QProcess.NotRunning:
            proc.finished.disconnect(self._audio_died)
            if self._audio:
                self._audio.send("quit")
            if not proc.waitForFinished(500):
                proc.kill()
                proc.waitForFinished(500)
