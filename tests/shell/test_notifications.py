"""App notifications (Chromium, Chrome, notify-send) become plain, temporary Faction toasts."""
import asyncio
import os
import shutil
import subprocess

import pytest

from conftest import spin


def test_wanted_only_in_tv_session():
    from faction_shell import notifications as n
    assert n.wanted({"XDG_CURRENT_DESKTOP": "F4CTi0N"})
    assert not n.wanted({"XDG_CURRENT_DESKTOP": "KDE"})
    assert not n.wanted({"XDG_CURRENT_DESKTOP": "GNOME"})
    assert not n.wanted({})
    assert n.wanted({"XDG_CURRENT_DESKTOP": "gamescope", "FACTION_TIER": "full"})   # TV shell under gamescope
    assert not n.wanted({"XDG_CURRENT_DESKTOP": "gamescope"})                     # someone else's gamescope
    assert n.wanted({"XDG_CURRENT_DESKTOP": "KDE", "FACTION_NOTIFICATIONS": "1"})
    assert not n.wanted({"XDG_CURRENT_DESKTOP": "F4CTi0N", "FACTION_NOTIFICATIONS": "0"})


def test_to_toast():
    from faction_shell import notifications as n
    assert n.to_toast("Chromium", "New message", "www.example.com\n\nHello <b>there</b> &amp; hi") == \
        ("New message", "www.example.com\nHello there & hi", "browser")
    assert n.to_toast("Google Chrome", "", "Body") == ("Google Chrome", "Body", "browser")
    assert n.to_toast("", "", "") == ("Notification", "", "bell")
    assert n.to_toast("notify-send", "Hi", "")[2] == "bell"


@pytest.fixture
def private_bus():
    if not shutil.which("dbus-daemon"):
        pytest.skip("no dbus-daemon")
    p = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                         stdout=subprocess.PIPE, text=True)
    addr = p.stdout.readline().strip()
    yield addr
    p.terminate()
    p.wait(5)


def test_notify_over_dbus_shows_toast_and_expires(qapp, private_bus, monkeypatch):
    aio = pytest.importorskip("dbus_fast.aio")
    from dbus_fast import Variant
    from faction_shell import bus as busmod, notifications as n
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "F4CTi0N")
    monkeypatch.setattr(n, "SHOWN_S", 0.2)

    toasts = []

    class Handler:
        def notify(self, t, b, i):
            toasts.append((t, b, i))

    loop = asyncio.new_event_loop()
    b = busmod.Bus(connect=False)
    b._loop = loop

    async def run():
        server = await aio.MessageBus(bus_address=private_bus).connect()
        await b._export_notifications(server, Handler())
        client = await aio.MessageBus(bus_address=private_bus).connect()
        intro = await client.introspect(n.NAME, n.PATH)
        obj = client.get_proxy_object(n.NAME, n.PATH, intro)
        iface = obj.get_interface(n.NAME)
        closed = []
        iface.on_notification_closed(lambda i, r: closed.append((i, r)))
        assert await iface.call_get_capabilities() == ["body"]
        nid = await iface.call_notify("Chromium", 0, "", "Hello", "example.com\n\nHi",
                                      ["default", "Open"], {"urgency": Variant("y", 1)}, -1)
        assert nid > 0
        assert await iface.call_notify("Chromium", nid, "", "Hello 2", "", [], {}, -1) == nid
        for _ in range(50):
            if closed:
                break
            await asyncio.sleep(0.05)
        nid2 = await iface.call_notify("notify-send", 0, "", "Other", "", [], {}, -1)
        await iface.call_close_notification(nid2)
        for _ in range(20):
            if len(closed) >= 2:
                break
            await asyncio.sleep(0.05)
        client.disconnect()
        server.disconnect()
        return nid, nid2, closed

    nid, nid2, closed = loop.run_until_complete(run())
    loop.close()
    spin(qapp, until=lambda: len(toasts) >= 3)
    assert toasts[0] == ("Hello", "example.com\nHi", "browser")
    assert toasts[1][0] == "Hello 2" and toasts[2] == ("Other", "", "bell")
    # the replaced one closes once (expired), the other by CloseNotification
    assert (nid, n.EXPIRED) in closed and (nid2, n.CLOSED_BY_CALL) in closed


def test_not_claimed_outside_tv_session(qapp, private_bus, monkeypatch):
    aio = pytest.importorskip("dbus_fast.aio")
    from faction_shell import bus as busmod, notifications as n
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.delenv("FACTION_NOTIFICATIONS", raising=False)
    loop = asyncio.new_event_loop()
    b = busmod.Bus(connect=False)
    b._loop = loop

    async def run():
        server = await aio.MessageBus(bus_address=private_bus).connect()
        await b._export_notifications(server, object())
        client = await aio.MessageBus(bus_address=private_bus).connect()
        from dbus_fast import Message
        r = await client.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                      interface="org.freedesktop.DBus", member="NameHasOwner",
                                      signature="s", body=[n.NAME]))
        client.disconnect()
        server.disconnect()
        return r.body[0]

    assert loop.run_until_complete(run()) is False
    loop.close()


def test_repeated_update_toast_shows_once():
    from types import SimpleNamespace
    from faction_shell.backend import Shell as Backend
    got = []
    me = SimpleNamespace(toast=SimpleNamespace(emit=lambda *a: got.append(a)),
                         UPDATE_TOAST_QUIET_S=Backend.UPDATE_TOAST_QUIET_S)
    for _ in range(3):
        Backend.notify(me, "Faction update ready", "It installs the next time Faction restarts.", "update")
    Backend.notify(me, "Faction updated", "Now on app version 9.", "update")
    for _ in range(2):                       # other toasts are never dropped
        Backend.notify(me, "Hi", "same", "bell")
    assert [a[0] for a in got] == ["Faction update ready", "Faction updated", "Hi", "Hi"]
