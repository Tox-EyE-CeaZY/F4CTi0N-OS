"""hidraw bridge for the gen-1 Siri Remote, against a fake /sys/class/hidraw and a FIFO node."""
import asyncio
import os

from faction.input import siri
from faction.input.core import InputCore
from faction.input.emitter import RecordingEmitter


def hidraw(sysdir, node, hid_id, name="", uniq="aa:bb:cc:dd:ee:ff"):
    d = sysdir / node / "device"
    d.mkdir(parents=True)
    (d / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID={hid_id}\nHID_NAME={name}\n"
                              f"HID_UNIQ={uniq}\n")


def test_match():
    assert siri.match({"HID_ID": "0005:0000004C:0000026D"}) == 0x026D
    assert siri.match({"HID_ID": "0005:0000004C:00000266"}) == 0x0266
    assert siri.match({"HID_ID": "0005:0000004C:00000999", "HID_NAME": "Siri Remote"}) == 0x0999
    assert siri.match({"HID_ID": "0005:0000004C:00000267"}) is None     # Magic Keyboard
    assert siri.match({"HID_ID": "0003:000005AC:0000026D"}) is None     # USB
    assert siri.match({}) is None


def test_bridge_attaches_reads_and_detaches(tmp_path, store):
    sysdir, dev = tmp_path / "sys", tmp_path / "dev"
    dev.mkdir()
    hidraw(sysdir, "hidraw0", "0005:0000004C:0000026D", uniq="48:a9:1c:00:00:01")
    hidraw(sysdir, "hidraw1", "0003:0000046D:0000C52B")                 # some USB receiver
    os.mkfifo(dev / "hidraw0")      # ioctl fails on a FIFO: logged, the node is still used

    async def go():
        em = RecordingEmitter()
        core = InputCore(em, store, clock=lambda: 0.0)
        kicks = []
        br = siri.SiriBridge(core, lambda: kicks.append(1), sys_hidraw=sysdir, dev=dev)
        br.rescan()
        assert list(br.active) == ["hidraw0"]
        (d,) = core.devices.values()
        assert d.mapper.profile["id"] == "apple-siri-remote" and d.info.uniq == "48:a9:1c:00:00:01"
        w = os.open(dev / "hidraw0", os.O_WRONLY | os.O_NONBLOCK)
        os.write(w, bytes([siri.REPORT_ID, 0, 0x20]))           # Menu down
        await asyncio.sleep(0.05)
        assert kicks and d.mapper is not None
        # remote went to sleep: hidraw node gone
        os.close(w)
        (sysdir / "hidraw0" / "device" / "uevent").unlink()
        (sysdir / "hidraw0" / "device").rmdir()
        (sysdir / "hidraw0").rmdir()
        br.rescan()
        assert br.active == {} and core.devices == {}
    asyncio.run(go())
