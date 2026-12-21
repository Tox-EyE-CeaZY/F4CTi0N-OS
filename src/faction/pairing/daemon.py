"""faction-paird entry point: wires BlueZ, the policy manager, input watching and D-Bus.

Runs once per machine as system user `faction` (system bus); pairings are device-wide and
survive profile switches (docs/USERS.md).
"""
import asyncio
import json
import logging
import signal as _signal

from dbus_fast import Message, MessageType
from dbus_fast.aio import MessageBus

from ..common import bus as lbus
from ..common import settings as lsettings
from . import inputs
from .bluez import Agent, BlueZ
from .manager import PairingManager
from .service import PairingInterface

log = logging.getLogger("faction.paird")
INPUT_POLL_S = 2.0
BRIDGED_PROFILES = {"apple-siri-remote"}


async def _watch_inputd(bus: MessageBus, mgr: PairingManager) -> None:
    """Listen to org.faction.Input: IR key presses count as a working remote; device changes
    trigger an immediate re-check. Optional: paird works without inputd."""
    ir_ids: set[str] = set()

    def devices(js: str) -> None:
        try:
            devs = json.loads(js)
            ir_ids.clear()
            ir_ids.update(d["id"] for d in devs if d.get("bus") == "ir")
            # Remotes inputd bridges itself (Siri Remote via hidraw) have no /dev/input node,
            # so /proc/bus/input never shows them: count them from inputd's list.
            mgr.bridged_inputs = sum(1 for d in devs if d.get("profile") in BRIDGED_PROFILES
                                     and d.get("usable", True))
        except (ValueError, KeyError, TypeError, AttributeError):
            pass

    def handler(msg: Message):
        if msg.message_type != MessageType.SIGNAL or msg.interface != "org.faction.Input":
            return None
        if msg.member == "DevicesChanged":
            devices(msg.body[0])
        elif msg.member == "Action" and msg.body[1] in ir_ids:
            mgr.note_ir_activity()
        return None

    bus.add_message_handler(handler)
    await bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                               interface="org.freedesktop.DBus", member="AddMatch", signature="s",
                               body=["type='signal',interface='org.faction.Input'"]))
    try:
        reply = await bus.call(Message(destination="org.faction.Input", path="/org/faction/Input",
                                           interface="org.faction.Input", member="ListDevices"))
        if reply.message_type == MessageType.METHOD_RETURN:
            devices(reply.body[0])
    except Exception:
        pass


async def _poll_inputs(mgr: PairingManager, count_internal: bool) -> None:
    while True:
        mgr.update_inputs(len(inputs.scan(count_internal)))
        await asyncio.sleep(INPUT_POLL_S)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    cfg = lsettings.load()
    bt = BlueZ()
    mgr = PairingManager(bt, cfg, ir_available=inputs.has_ir_receiver())

    # Device-level service (docs/USERS.md §4): org.faction.Pairing, BlueZ and org.faction.Input
    # all live on the system bus, so one connection serves all three.
    sysbus = await lbus.serve("Pairing", PairingInterface(mgr))
    bt.bus = sysbus
    await bt.start()
    await bt.register_agent(Agent(mgr.agent_allows, mgr.agent_show_code))
    await _watch_inputd(sysbus, mgr)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (_signal.SIGTERM, _signal.SIGINT):
        loop.add_signal_handler(s, stop.set)
    poller = asyncio.ensure_future(_poll_inputs(mgr, bool(cfg.get("pairing.count_internal", False))))
    await stop.wait()
    poller.cancel()
    if mgr.state != "idle":
        await mgr.stop_seeking(dismissed=False)


def run() -> None:
    asyncio.run(main())
