"""YouTube picture-in-picture on Home (shell/faction_shell/pip.py)."""
import base64
import time

from conftest import spin


class FakeDevTools:
    """Stands in for DevTools: records calls, answers like Chromium."""

    def __init__(self, video=None):
        from PySide6.QtCore import QObject, Signal

        class _Sig(QObject):
            event = Signal(str, "QVariant", str)
            closed = Signal()
        self._s = _Sig()
        self.event, self.closed = self._s.event, self._s.closed
        self.calls = []
        self.connected = False
        self.video = video if video is not None else {"playing": True, "title": "Cats - YouTube",
                                                      "x": 0, "y": 0, "w": 1920, "h": 1080, "vw": 1920, "vh": 1080}

    def connect_to(self, path):
        self.connected = True
        return True

    def close(self):
        self.connected = False

    def call(self, method, params=None, session="", cb=None):
        self.calls.append((method, params or {}, session))
        res = {}
        if method == "Target.getTargets":
            res = {"targetInfos": [{"type": "service_worker", "url": "chrome-extension://x", "targetId": "W"},
                                   {"type": "page", "url": "https://www.youtube.com/tv#/watch?v=abc", "targetId": "T1"}]}
        elif method == "Target.attachToTarget":
            res = {"sessionId": "S1"}
        elif method == "Runtime.evaluate":
            expr = params["expression"]
            if "v.paused ? v.play()" in expr or "if (v.paused) v.play()" in expr:
                self.video["playing"] = not self.video["playing"]
                res = {"result": {"value": self.video["playing"]}}
            elif "v.currentTime = 0" in expr:            # Back: restart when past 5 s
                t = self.video.get("t", 0)
                if t > 5:
                    self.video["t"] = 0
                res = {"result": {"value": t > 5}}
            elif "v.pause()" in expr and "for (const v" in expr:
                self.video["playing"] = False
                res = {"result": {"value": True}}
            else:
                res = {"result": {"value": dict(self.video) if self.video else None}}
        if cb:
            cb(res, None)
        return len(self.calls)

    def methods(self):
        return [c[0] for c in self.calls]


def jpeg(w=64, h=36):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(0xff3366)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPG")
    return base64.b64encode(bytes(ba.data())).decode()


def make(video=None):
    from faction_shell.pip import Pip
    dt = FakeDevTools(video)
    return Pip(devtools=dt, path="/nonexistent"), dt


def test_starts_only_for_a_playing_video(qapp):
    pip, dt = make()
    pip.start()
    assert pip.active and pip.playing and pip.title == "Cats - YouTube"
    m = dt.methods()
    assert m[:3] == ["Target.getTargets", "Target.attachToTarget", "Runtime.evaluate"]
    assert dt.calls[1][1] == {"targetId": "T1", "flatten": True}      # the YouTube page, not the worker
    cast = next(c for c in dt.calls if c[0] == "Page.startScreencast")
    assert cast[2] == "S1" and cast[1]["format"] == "jpeg"

    paused, dt2 = make({"playing": False, "title": "x", "x": 0, "y": 0, "w": 10, "h": 10, "vw": 10, "vh": 10})
    paused.start()
    assert not paused.active and "Page.startScreencast" not in dt2.methods() and not dt2.connected
    browsing, dt3 = make({})
    browsing.start()
    assert not browsing.active


def test_frames_are_acked_and_shown(qapp):
    pip, dt = make()
    pip.start()
    seen = []
    pip.frameChanged.connect(lambda: seen.append(pip.frame))
    dt.event.emit("Page.screencastFrame", {"data": jpeg(), "sessionId": 7,
                                           "metadata": {"deviceWidth": 1920, "offsetTop": 0}}, "S1")
    assert seen == [1] and not pip.image().isNull()
    assert ("Page.screencastFrameAck", {"sessionId": 7}, "S1") in dt.calls
    dt.event.emit("Page.screencastFrame", {"data": jpeg(), "sessionId": 8}, "OTHER")   # an old session
    assert seen == [1]


def test_toggle_close_expand(qapp):
    pip, dt = make()
    pip.start()
    pip.toggle()
    assert not pip.playing and not dt.video["playing"]
    assert pip.remote("play_pause") and pip.playing
    assert not pip.remote("seek")
    pip.close()
    assert not pip.active and not dt.video["playing"]          # closing pauses YouTube
    assert "Page.stopScreencast" in dt.methods() and not dt.connected

    pip, dt = make()
    pip.start()
    asked = []
    pip.expandRequested.connect(asked.append)
    pip.expand()
    assert asked == ["builtin:youtube"] and not pip.active and dt.video["playing"]   # keeps playing
    assert not pip.remote("play_pause")


def test_next_and_back(qapp):
    def keys(dt):
        return [(c[1]["type"], c[1]["key"], c[2]) for c in dt.calls if c[0] == "Input.dispatchKeyEvent"]
    pip, dt = make()
    pip.next()                                   # not showing: nothing to do
    assert keys(dt) == []
    pip.start()
    assert pip.remote("next")
    assert keys(dt) == [("rawKeyDown", "MediaTrackNext", "S1"), ("keyUp", "MediaTrackNext", "S1")]
    dt.calls.clear()
    dt.video["t"] = 42.0
    pip.prev()                                   # well into the video: start it over
    assert dt.video["t"] == 0 and keys(dt) == []
    assert pip.remote("prev")                    # at the start: previous video
    assert keys(dt) == [("rawKeyDown", "MediaTrackPrevious", "S1"), ("keyUp", "MediaTrackPrevious", "S1")]


def test_youtube_quitting_hides_it(qapp):
    pip, dt = make()
    pip.start()
    dt.closed.emit()
    assert not pip.active


def test_crop_to_the_video():
    from faction_shell.pip import video_crop
    full = {"x": 0, "y": 0, "w": 1920, "h": 1080, "vw": 1920}
    assert video_crop(640, 360, {"deviceWidth": 1920}, full) is None
    r = video_crop(640, 360, {"deviceWidth": 1920}, {"x": 960, "y": 0, "w": 960, "h": 540, "vw": 1920})
    assert (r.x(), r.y(), r.width(), r.height()) == (320, 0, 320, 180)
    assert video_crop(640, 360, {"deviceWidth": 1920}, {"x": 0, "y": 0, "w": 200, "h": 100}) is None  # a tile preview
    assert video_crop(640, 360, None, None) is None


def test_devtools_client_parses_nul_framed_messages(qapp):
    from faction_shell.pip import DevTools
    dt = DevTools()
    got, events = [], []
    dt._pending[1] = lambda r, e: got.append((r, e))
    dt._pending[2] = lambda r, e: got.append((r, e))
    dt.event.connect(lambda m, p, s: events.append((m, s)))
    dt.dispatch({"id": 1, "result": {"a": 1}})
    dt.dispatch({"id": 2, "error": {"message": "nope"}})
    dt.dispatch({"method": "Page.screencastFrame", "params": {}, "sessionId": "S"})
    assert got == [({"a": 1}, None), (None, "nope")] and events == [("Page.screencastFrame", "S")]


def shell(tmp_path):
    from faction_shell.bus import Bus
    from faction_shell.providers import Providers
    from faction_shell.backend import Shell
    sh = Shell(Bus(mock=True, connect=False), "full", True, Providers(use_mock=True), pins_file=tmp_path / "pins.json")
    pip, dt = make()
    sh.pip.deleteLater()
    sh.pip = pip
    pip.expandRequested.connect(sh.switchToApp)
    sh.providers.game_overlay = lambda cb, over_ok=False: cb([], False)
    return sh, pip, dt


def test_home_from_youtube_starts_pip(qapp, tmp_path):
    sh, pip, dt = shell(tmp_path)
    sh._front_id = "builtin:browser"
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert not pip.active
    sh._home_at = -1e9
    sh._front_id = "builtin:youtube"
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert pip.active and sh._front_id is None


def test_app_in_front_hides_or_closes_pip(qapp, tmp_path):
    sh, pip, dt = shell(tmp_path)
    pip.start()
    sh._pip_at = time.monotonic()
    sh._pip_follow("builtin:youtube")          # just after Home: still reads as in front, ignore
    assert pip.active
    sh._pip_at = -1e9
    sh._pip_follow(None)                       # Faction in front
    assert pip.active
    sh._pip_follow("builtin:youtube")          # YouTube itself came back: hide, keep playing
    assert not pip.active and dt.video["playing"]
    pip.start()
    sh._pip_follow("app:org.kodi")             # something else: pause it
    assert not pip.active and not dt.video["playing"]


def test_expand_switches_to_youtube(qapp, tmp_path):
    sh, pip, dt = shell(tmp_path)
    switched = []
    sh.providers.switch_app = lambda app_id, cb=lambda _r: None: switched.append(app_id)
    pip.start()
    pip.expand()
    assert switched == ["builtin:youtube"]


def test_play_pause_goes_to_pip_when_faction_is_in_front(qapp, tmp_path, monkeypatch):
    sh, pip, dt = shell(tmp_path)
    pip.start()
    monkeypatch.setattr(type(sh), "_media_keys_ours", lambda self: True)
    remote = []
    monkeypatch.setattr(sh.player, "remote", lambda a: remote.append(a))
    sh.bus.factionSignal.emit("Input", "Action", ["play_pause", "r"])
    assert not dt.video["playing"] and remote == []
    pip.stop()
    sh.bus.factionSignal.emit("Input", "Action", ["play_pause", "r"])
    assert remote == ["play_pause"]


def test_ambient_animation_stops_while_an_app_is_in_front(qapp, tmp_path):
    sh, pip, dt = shell(tmp_path)
    seen = []
    sh.frontChanged.connect(lambda: seen.append(sh.appInFront))
    sh._set_front("builtin:waydroid")
    sh._set_front("builtin:waydroid")          # no change, no signal
    assert sh.appInFront and seen == [True]
    sh.bus.factionSignal.emit("Input", "Action", ["home", "r"])
    assert not sh.appInFront and seen == [True, False]
