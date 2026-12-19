"""D-Bus helpers (dbus-next, asyncio). Every service follows docs/IPC.md naming."""
from dbus_next.aio import MessageBus

BUS_PREFIX = "org.faction."


def names(component: str) -> tuple[str, str]:
    """Return (bus_name/interface, object_path) for a component, e.g. 'Input'."""
    return BUS_PREFIX + component, "/org/faction/" + component


async def serve(component: str, interface_obj) -> MessageBus:
    bus = await MessageBus().connect()
    name, path = names(component)
    bus.export(path, interface_obj)
    await bus.request_name(name)
    return bus


async def proxy(bus: MessageBus, component: str):
    name, path = names(component)
    intro = await bus.introspect(name, path)
    return bus.get_proxy_object(name, path, intro).get_interface(name)
