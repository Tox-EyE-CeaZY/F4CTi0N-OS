"""D-Bus helpers (dbus-fast, asyncio). Naming per docs/IPC.md, bus choice per docs/USERS.md §4."""
from dbus_fast import BusType
from dbus_fast.aio import MessageBus

BUS_PREFIX = "org.faction."

# Device-level services: one per machine, system bus. Everything else: session bus.
SYSTEM_COMPONENTS = {"Input", "Pairing", "Media", "Remote", "Updater", "Accounts", "Packages", "Network", "Desktop", "Power", "Clock", "Console"}


def names(component: str) -> tuple[str, str]:
    """Return (bus_name/interface, object_path) for a component, e.g. 'Input'."""
    return BUS_PREFIX + component, "/org/faction/" + component


def bus_type(component: str) -> BusType:
    return BusType.SYSTEM if component in SYSTEM_COMPONENTS else BusType.SESSION


async def connect(component: str) -> MessageBus:
    return await MessageBus(bus_type=bus_type(component)).connect()


async def serve(component: str, interface_obj) -> MessageBus:
    bus = await connect(component)
    name, path = names(component)
    bus.export(path, interface_obj)
    await bus.request_name(name)
    return bus


async def proxy(a, b=None):
    """Interface proxy for another component.

    proxy("Media") opens the right bus; proxy(bus, "Media") reuses an open one.
    """
    bus, component = (b, a) if isinstance(a, str) else (a, b)
    bus = bus or await connect(component)
    name, path = names(component)
    intro = await bus.introspect(name, path)
    return bus.get_proxy_object(name, path, intro).get_interface(name)
