"""faction-inputd main loop. Runs as system user `faction` (groups input), system bus."""
from __future__ import annotations

import asyncio
import logging
import signal
import sys

from faction.common import settings as settings_mod
from .core import InputCore
from .emitter import Emitter, UInputEmitter
from .profiles import ProfileStore

log = logging.getLogger("faction.inputd")


class NullEmitter(Emitter):
    def key(self, keyname, value):
        pass

    def rel(self, dx, dy, wheel=0, hwheel=0):
        pass


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    try:
        emitter: Emitter = UInputEmitter()
    except Exception as e:
        log.error("cannot create uinput device (need /dev/uinput access): %s", e)
        emitter = NullEmitter()

    wake = asyncio.Event()
    iface = None

    def on_signal(name: str, *args) -> None:
        if iface is not None:
            iface.emit(name, *args)

    core = InputCore(emitter, ProfileStore(), signal=on_signal, settings=settings_mod.load())

    try:
        from faction.common import bus as busmod
        from .service import InputInterface
        iface = InputInterface(core)
        await busmod.serve("Input", iface)
    except Exception as e:      # keep remotes working even if D-Bus policy is missing
        log.error("D-Bus org.faction.Input unavailable: %s", e)
        iface = None

    from .evdev_source import EvdevSource
    src = EvdevSource(core, wake.set)
    src.scan()
    core.announce(force=True)

    tasks = [asyncio.ensure_future(src.watch())]
    try:
        from .siri import SiriBridge
        tasks.append(asyncio.ensure_future(SiriBridge(core, wake.set).run()))
    except Exception as e:
        log.info("Siri bridge off: %s", e)

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    loop.add_signal_handler(signal.SIGHUP, core.reload_profiles)

    async def timers():
        while True:
            wake.clear()
            deadline = core.poll()
            timeout = None if deadline is None else max(0.0, deadline - loop.time())
            try:
                await asyncio.wait_for(wake.wait(), timeout)
            except asyncio.TimeoutError:
                pass
    tasks.append(asyncio.ensure_future(timers()))

    await stop.wait()
    for t in tasks:
        t.cancel()
    for dev in list(core.devices):
        core.remove_device(dev)        # releases held keys, ungrabs via close
    emitter.close()
    return 0


def run() -> None:
    sys.exit(asyncio.run(main()))
