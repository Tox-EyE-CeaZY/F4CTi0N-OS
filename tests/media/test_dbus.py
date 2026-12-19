"""org.faction.Media over a private session bus. Skipped if dbus-daemon is missing."""
import asyncio
import json
import os
import shutil
import subprocess

import pytest

dbus_fast = pytest.importorskip("dbus_fast")
pytestmark = pytest.mark.skipif(not shutil.which("dbus-daemon"), reason="no dbus-daemon")


@pytest.fixture
def session_bus(monkeypatch):
    p = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                         stdout=subprocess.PIPE, text=True)
    addr = p.stdout.readline().strip()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", addr)
    monkeypatch.setenv("DBUS_SYSTEM_BUS_ADDRESS", addr)  # device daemons use the system bus
    yield addr
    p.terminate()
    p.wait()


def test_service_roundtrip(tmp_path, session_bus):
    from faction.common import bus as lbus
    from faction.media.core import MediaCore
    from faction.media.service import MediaInterface
    from faction.media.volumes import StaticBackend

    usb = tmp_path / "USB"
    usb.mkdir()
    (usb / "a.mp4").write_bytes(b"1234")

    async def go():
        iface = MediaInterface()
        iface.core = MediaCore(tmp_path / "m.db", tmp_path / "Downloads",
                               [StaticBackend([usb], removable=True)], emit=iface.emit,
                               prober=None, make_thumbs=False)
        server = await lbus.serve("Media", iface)
        client = await dbus_fast.aio.MessageBus().connect()
        proxy = await lbus.proxy(client, "Media")
        got = []
        proxy.on_volume_added(lambda v: got.append(json.loads(v)))
        await iface.core.start()
        await asyncio.sleep(0.5)
        vols = json.loads(await proxy.call_list_volumes())
        items = json.loads(await proxy.call_query("video", "", 0, 10))
        await iface.core.stop()
        client.disconnect()
        server.disconnect()
        return got, vols, items

    got, vols, items = asyncio.run(go())
    assert got and got[0]["label"] == "USB"
    assert {v["id"] for v in vols} == {"dir-usb", "downloads"}
    assert items[0]["path"] == str(usb / "a.mp4")
