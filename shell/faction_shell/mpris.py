"""Follow whatever else is playing on the session bus (MPRIS): the browser and the YouTube app.

Chromium publishes org.mpris.MediaPlayer2.chromium.instance<pid> while a page plays media, with the
page's title/artist/art, position and Play/Pause/Next/Previous. Player (player.py) shows it in Now
Playing, the top-bar chip and the quick menu, and sends the same controls back, so a video in the
browser is a first-class thing that is playing, not a window that happens to make noise.

A small thread polls once a second (cheap: one ListNames, plus GetAll for the players found); signals
for dozens of properties on several players aren't worth the complexity here.
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading

from PySide6.QtCore import QObject, Signal

log = logging.getLogger("faction.mpris")

PREFIX = "org.mpris.MediaPlayer2."
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
POLL_S = 1.0


def _val(v):
    """dbus-fast Variant -> plain value."""
    return getattr(v, "value", v)


def parse_state(name: str, props: dict) -> dict:
    """GetAll(Player) properties -> the plain dict Player works with."""
    p = {k: _val(v) for k, v in (props or {}).items()}
    md = {k: _val(v) for k, v in (p.get("Metadata") or {}).items()}
    artists = md.get("xesam:artist") or []
    if isinstance(artists, str):
        artists = [artists]
    length_us = md.get("mpris:length") or 0
    try:
        length = float(length_us) / 1_000_000
    except (TypeError, ValueError):
        length = 0.0
    try:
        position = float(p.get("Position") or 0) / 1_000_000
    except (TypeError, ValueError):
        position = 0.0
    return {
        "name": name,
        "status": str(p.get("PlaybackStatus") or "Stopped"),
        "title": str(md.get("xesam:title") or ""),
        "artist": ", ".join(str(a) for a in artists),
        "album": str(md.get("xesam:album") or ""),
        "art": str(md.get("mpris:artUrl") or ""),
        "length": length,
        "position": position,
        "can_next": bool(p.get("CanGoNext")),
        "can_prev": bool(p.get("CanGoPrevious")),
        "can_seek": bool(p.get("CanSeek")),
    }


def pick(states: list[dict], current: str = "") -> dict | None:
    """The player to show: one that's playing (keeping the current one while it still is), else the
    current/most recent paused one that has something to show. Stopped players show nothing."""
    live = [s for s in states if s["status"] in ("Playing", "Paused") and (s["title"] or s["length"])]
    playing = [s for s in live if s["status"] == "Playing"]
    for group in (playing, live):
        for s in group:
            if s["name"] == current:
                return s
        if group:
            return group[0]
    return None


class MprisWatcher(QObject):
    """Emits changed(dict | None) whenever the picked player's state changes."""

    changed = Signal(object)
    _got = Signal(object)

    def __init__(self, parent=None, poll_s: float = POLL_S, address: str | None = None):
        super().__init__(parent)
        self._poll = poll_s
        self._address = address
        self._loop: asyncio.AbstractEventLoop | None = None
        self._bus = None
        self._current = ""
        self._last: dict | None = None
        self._states: list[dict] = []
        self._pids: dict[str, list[int]] = {}    # player bus name -> owner pids (names are unique per owner)
        self._stop = False
        self._got.connect(self._on_state)

    # ---- lifecycle ----
    def start(self):
        threading.Thread(target=self._thread, name="faction-mpris", daemon=True).start()

    def stop(self):
        self._stop = True
        loop = self._loop
        if loop:
            def _halt():
                for t in asyncio.all_tasks(loop):
                    t.cancel()
                loop.call_later(0.05, loop.stop)
            loop.call_soon_threadsafe(_halt)

    def _thread(self):
        try:
            from dbus_fast import BusType
            from dbus_fast.aio import MessageBus
        except Exception:
            try:
                from dbus_next import BusType
                from dbus_next.aio import MessageBus
            except Exception:
                log.info("no D-Bus library: web playback won't show in Now Playing")
                return
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.create_task(self._run(MessageBus, BusType))
        self._loop.run_forever()

    async def _connect(self, MessageBus, BusType):
        kw = {"bus_address": self._address} if self._address else {"bus_type": BusType.SESSION}
        return await MessageBus(**kw).connect()

    async def _run(self, MessageBus, BusType):
        try:
            await self._loop_forever(MessageBus, BusType)
        finally:
            if self._bus is not None:
                try:
                    self._bus.disconnect()
                except Exception:
                    pass

    async def _loop_forever(self, MessageBus, BusType):
        delay = 1.0
        while not self._stop:
            try:
                if self._bus is None:
                    self._bus = await self._connect(MessageBus, BusType)
                    delay = 1.0
                self._got.emit(await self._scan())
            except Exception as e:
                log.debug("mpris scan failed: %s", e)
                self._bus = None
                delay = min(delay * 2, 15.0)
                await asyncio.sleep(delay)
                continue
            await asyncio.sleep(self._poll)

    # ---- bus access ----
    async def _call(self, dest, path, iface, member, sig="", body=()):
        from dbus_fast import Message, MessageType
        reply = await self._bus.call(Message(destination=dest, path=path, interface=iface,
                                             member=member, signature=sig, body=list(body)))
        if reply is None or reply.message_type != MessageType.METHOD_RETURN:
            raise RuntimeError(f"{iface}.{member}: {getattr(reply, 'error_name', 'no reply')}")
        return reply.body

    async def _scan(self) -> list[dict]:
        names = (await self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                  "ListNames"))[0]
        out = []
        for n in names:
            if not n.startswith(PREFIX):
                continue
            try:
                props = (await self._call(n, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties",
                                          "GetAll", "s", [PLAYER_IFACE]))[0]
                st = parse_state(n, props)
                st["pids"] = await self._owner_pids(n)
                out.append(st)
            except Exception as e:     # the player went away between ListNames and GetAll
                log.debug("%s: %s", n, e)
        return out

    async def _owner_pids(self, name: str) -> list[int]:
        """Processes behind a player, so the app that plays can be told apart (apps behind Faction
        that play music aren't frozen): the D-Bus connection's pid, and Chromium's own pid suffix
        (instance<pid>; the pid inside the sandbox for Flatpak Chrome)."""
        if name not in self._pids:
            pids = []
            m = re.search(r"\.instance(\d+)$", name)
            if m:
                pids.append(int(m.group(1)))
            try:
                pids.append(int((await self._call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                                  "org.freedesktop.DBus", "GetConnectionUnixProcessID",
                                                  "s", [name]))[0]))
            except Exception:
                pass
            if len(self._pids) > 64:
                self._pids.clear()
            self._pids[name] = pids
        return self._pids[name]

    def playing_pids(self) -> set[int]:
        """Every process behind a player that is playing right now (any thread may ask)."""
        return {p for s in list(self._states) if s.get("status") == "Playing" for p in s.get("pids") or []}

    def _on_state(self, states):
        self._states = states
        s = pick(states, self._current)
        self._current = s["name"] if s else ""
        if s != self._last:
            self._last = s
            self.changed.emit(s)

    # ---- controls (from the Qt thread) ----
    def control(self, method: str, *args):
        """Play / Pause / PlayPause / Next / Previous / Stop, or Seek(relative microseconds)."""
        self.control_player(self._current, method, *args)

    def playing_names(self) -> list[str]:
        """Every player that is playing right now (not just the one shown)."""
        return [s["name"] for s in self._states if s["status"] == "Playing"]

    def control_player(self, name: str, method: str, *args):
        if not (name and self._loop and self._bus):
            return
        sig = {"Seek": "x"}.get(method, "")
        asyncio.run_coroutine_threadsafe(
            self._call(name, "/org/mpris/MediaPlayer2", PLAYER_IFACE, method, sig, list(args)), self._loop)
