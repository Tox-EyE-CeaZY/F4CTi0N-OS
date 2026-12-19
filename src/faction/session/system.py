"""faction-system: root daemon hosting org.faction.Accounts and org.faction.Network (system bus)."""
import asyncio
import signal

from faction.common import bus as lbus
from .accounts import AccountsInterface
from .network import NetworkInterface
from .desktop import DesktopInterface
from .power import PowerInterface


async def run() -> None:
    await lbus.serve("Accounts", AccountsInterface())
    await lbus.serve("Network", NetworkInterface())
    await lbus.serve("Desktop", DesktopInterface())
    await lbus.serve("Power", PowerInterface())
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(s, stop.set)
    await stop.wait()


if __name__ == "__main__":
    asyncio.run(run())
