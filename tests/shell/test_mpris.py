"""Browser/YouTube playback in Now Playing: MPRIS parsing, which player to show, the Player's web
mode, and a real round trip against a fake Chromium-style MPRIS service on a private bus."""
import asyncio
import shutil
import subprocess
import threading

import pytest

from conftest import spin
from faction_shell import mpris
from faction_shell.mpris import parse_state, pick
from faction_shell.player import Player


class V:                                   # stands in for dbus-fast's Variant
    def __init__(self, value):
        self.value = value


def props(status="Playing", title="Cat video", artist=("Cats",), length=120_000_000, position=5_000_000, **kw):
    p = {"PlaybackStatus": V(status), "Position": V(position), "CanGoNext": V(True), "CanGoPrevious": V(False),
         "CanSeek": V(True),
         "Metadata": V({"xesam:title": V(title), "xesam:artist": V(list(artist)), "mpris:length": V(length),
                        "mpris:artUrl": V("https://i.ytimg.com/vi/x/hq.jpg")})}
    p.update(kw)
    return p


def test_parse_state():
    s = parse_state("org.mpris.MediaPlayer2.chromium.instance7", props())
    assert (s["status"], s["title"], s["artist"]) == ("Playing", "Cat video", "Cats")
    assert s["length"] == 120 and s["position"] == 5
    assert s["can_next"] and not s["can_prev"] and s["can_seek"]
    assert s["art"].startswith("https://")


def test_parse_state_copes_with_missing_fields():
    s = parse_state("x", {"PlaybackStatus": V("Paused")})
    assert s["title"] == "" and s["length"] == 0 and s["position"] == 0 and not s["can_next"]
    assert parse_state("x", {"Metadata": V({"xesam:artist": V("Solo")})})["artist"] == "Solo"


def test_pick_prefers_playing_and_sticks_to_the_current_player():
    a = parse_state("a", props("Paused"))
    b = parse_state("b", props("Playing", title="B"))
    c = parse_state("c", props("Playing", title="C"))
    assert pick([a, b, c])["name"] == "b"
    assert pick([a, b, c], current="c")["name"] == "c"      # no flip-flopping between two playing pages
    assert pick([a, b], current="a")["name"] == "b"         # playing beats a paused current one
    assert pick([a])["name"] == "a"                          # paused stays visible (resume from Now Playing)
    assert pick([parse_state("d", props("Stopped"))]) is None
    assert pick([parse_state("e", props("Playing", title="", length=0))]) is None   # nothing to show
    assert pick([]) is None


def test_player_shows_and_controls_web_media(qapp, monkeypatch):
    p = Player(mock=True)
    monkeypatch.setattr("faction_shell.player.DEBOUNCE_S", 0)
    sent = []
    p._mpris = type("M", (), {"control": lambda self, m, *a: sent.append((m, a)), "stop": lambda self: None})()
    assert not p.active
    p._ext_changed(parse_state("b", props()))
    assert p.active and p.kind == "web" and p.playing
    assert (p.title, p.artist) == ("Cat video", "Cats")
    assert p.duration == 120 and p.position == 5 and p.hasNext and not p.hasPrev
    p.toggle()
    assert sent[-1][0] == "Pause" and not p.playing
    p.toggle()
    assert sent[-1][0] == "Play" and p.playing
    p.next()
    assert sent[-1][0] == "Next"
    p.prev()                                   # CanGoPrevious is false: nothing is sent
    assert sent[-1][0] == "Next"
    p.seekTo(65)
    assert sent[-1] == ("Seek", (60_000_000,))
    # the page closes: the chip goes away
    p._ext_changed(None)
    assert not p.active and p.kind == ""


def test_our_own_playback_wins_over_the_browser(qapp):
    p = Player(mock=True)
    p._ext_changed(parse_state("b", props(title="Web")))
    p.playQueue([{"title": "Song", "path": "/m/s.flac", "kind": "audio", "duration": 100}], 0)
    assert p.kind == "audio" and p.title == "Song"


# ---- real bus ----

def _run_with_bus(test, tmp_path):
    """Run `test(address)` inside a private session bus."""
    dbd = shutil.which("dbus-daemon")
    proc = subprocess.Popen([dbd, "--session", "--nofork", "--print-address=1"], stdout=subprocess.PIPE, text=True)
    try:
        test(proc.stdout.readline().strip())
    finally:
        proc.terminate()
        proc.wait(5)


@pytest.mark.skipif(not shutil.which("dbus-daemon"), reason="needs dbus-daemon")
def test_watcher_follows_a_real_mpris_service_and_sends_controls(qapp, tmp_path):
    pytest.importorskip("dbus_fast")
    from dbus_fast import Variant
    from dbus_fast.aio import MessageBus
    from dbus_fast.service import ServiceInterface, dbus_property, method, PropertyAccess

    calls = []
    state = {"status": "Playing"}

    class Player_(ServiceInterface):
        def __init__(self):
            super().__init__("org.mpris.MediaPlayer2.Player")

        @dbus_property(access=PropertyAccess.READ)
        def PlaybackStatus(self) -> "s":
            return state["status"]

        @dbus_property(access=PropertyAccess.READ)
        def Metadata(self) -> "a{sv}":
            return {"xesam:title": Variant("s", "Cat video"), "xesam:artist": Variant("as", ["Cats"]),
                    "mpris:length": Variant("x", 90_000_000)}

        @dbus_property(access=PropertyAccess.READ)
        def Position(self) -> "x":
            return 3_000_000

        @dbus_property(access=PropertyAccess.READ)
        def CanGoNext(self) -> "b":
            return True

        @dbus_property(access=PropertyAccess.READ)
        def CanGoPrevious(self) -> "b":
            return False

        @dbus_property(access=PropertyAccess.READ)
        def CanSeek(self) -> "b":
            return True

        @method()
        def Pause(self):
            calls.append("Pause")
            state["status"] = "Paused"

        @method()
        def Next(self):
            calls.append("Next")

    def body(address):
        ready = threading.Event()
        stop = threading.Event()

        def service():
            async def main():
                bus = await MessageBus(bus_address=address).connect()
                bus.export("/org/mpris/MediaPlayer2", Player_())
                await bus.request_name("org.mpris.MediaPlayer2.chromium.instance1")
                ready.set()
                while not stop.is_set():
                    await asyncio.sleep(0.05)
                bus.disconnect()
            asyncio.run(main())

        t = threading.Thread(target=service, daemon=True)
        t.start()
        assert ready.wait(5)
        seen = []
        w = mpris.MprisWatcher(poll_s=0.1, address=address)
        w.changed.connect(lambda s: seen.append(s))
        w.start()
        try:
            assert spin(qapp, until=lambda: seen and seen[-1], timeout=5000), "player found"
            assert seen[-1]["title"] == "Cat video" and seen[-1]["status"] == "Playing"
            assert seen[-1]["length"] == 90 and seen[-1]["position"] == 3
            w.control("Next")
            w.control("Pause")
            assert spin(qapp, until=lambda: "Pause" in calls and "Next" in calls, timeout=3000), calls
            assert spin(qapp, until=lambda: seen[-1] and seen[-1]["status"] == "Paused", timeout=3000)
        finally:
            w.stop()
            stop.set()
            t.join(3)

    _run_with_bus(body, tmp_path)
