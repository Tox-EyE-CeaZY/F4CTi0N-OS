"""faction-system: root daemon hosting org.faction.Accounts, Network, Desktop, Power, Clock, Console and Updater (system bus)."""
import asyncio
import signal

from faction.common import bus as lbus
from .accounts import AccountsInterface
from .network import NetworkInterface
from .desktop import DesktopInterface
from .power import PowerInterface
from .clock import ClockInterface
from .console import ConsoleService
from faction.updater.service import UpdaterInterface


async def run() -> None:
    await lbus.serve("Accounts", AccountsInterface())
    await lbus.serve("Network", NetworkInterface())
    await lbus.serve("Desktop", DesktopInterface())
    await lbus.serve("Power", PowerInterface())
    await lbus.serve("Clock", ClockInterface())
    updater = UpdaterInterface()
    await lbus.serve("Updater", updater)
    updater.start_pending_watch()
    await ConsoleService().serve(await lbus.connect("Console"))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(s, stop.set)
    await stop.wait()


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    asyncio.run(run())
