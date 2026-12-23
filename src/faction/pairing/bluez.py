"""Thin asyncio BlueZ client (system bus, dbus-fast low-level API) + pairing agent.

Only what paird needs: discovery, device objects/property updates (RSSI), pair/trust/connect,
remove, and an org.bluez.Agent1 so keyboards can show passkeys on the TV.
Talks to ``org.bluez`` by default; tests point it at a fake service on a private bus.
"""
import asyncio
import logging
import random
from typing import Any, Awaitable, Callable

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.errors import DBusError
from dbus_fast.service import ServiceInterface, method

log = logging.getLogger("faction.paird.bluez")

BLUEZ = "org.bluez"
ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
AGENT_MGR = "org.bluez.AgentManager1"
OM = "org.freedesktop.DBus.ObjectManager"
PROPS = "org.freedesktop.DBus.Properties"
AGENT_PATH = "/org/faction/PairingAgent"
PAIR_TIMEOUT_S = 30.0


def unwrap(v: Any) -> Any:
    if isinstance(v, Variant):
        return unwrap(v.value)
    if isinstance(v, dict):
        return {k: unwrap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    return v


class BluezError(Exception):
    def __init__(self, name: str, text: str = ""):
        super().__init__(f"{name}: {text}" if text else name)
        self.name = name
        self.bonded = False   # True: Pair() itself succeeded, a later step (connect) failed


# Callbacks the manager supplies to the agent.
PasskeyCb = Callable[[str, str], None]          # (device_path, code_to_show)
ConfirmCb = Callable[[str], bool]               # device_path -> accept?


class Agent(ServiceInterface):
    """KeyboardDisplay agent. Accepts only devices paird is pairing (or already trusts)."""

    def __init__(self, allow: ConfirmCb, show_code: PasskeyCb):
        super().__init__("org.bluez.Agent1")
        self._allow, self._show = allow, show_code

    def _check(self, device: str) -> None:
        if not self._allow(device):
            raise DBusError("org.bluez.Error.Rejected", "not initiated by F4CTi0N")

    @method()
    def Release(self) -> None:  # noqa: N802
        pass

    @method()
    def RequestPinCode(self, device: "o") -> "s":  # noqa: N802,F821
        # Legacy (pre-2.1) pairing. Keyboards must type the PIN; others use 0000.
        self._check(device)
        pin = f"{random.randint(0, 999999):06d}"
        self._show(device, pin)
        return pin

    @method()
    def DisplayPinCode(self, device: "o", pincode: "s") -> None:  # noqa: N802,F821
        self._check(device)
        self._show(device, pincode)

    @method()
    def RequestPasskey(self, device: "o") -> "u":  # noqa: N802,F821
        self._check(device)
        key = random.randint(0, 999999)
        self._show(device, f"{key:06d}")
        return key

    @method()
    def DisplayPasskey(self, device: "o", passkey: "u", entered: "q") -> None:  # noqa: N802,F821
        self._check(device)
        if entered == 0:
            self._show(device, f"{passkey:06d}")

    @method()
    def RequestConfirmation(self, device: "o", passkey: "u") -> None:  # noqa: N802,F821
        self._check(device)  # numeric comparison: gamepads/remotes have no display, auto-accept

    @method()
    def RequestAuthorization(self, device: "o") -> None:  # noqa: N802,F821
        self._check(device)

    @method()
    def AuthorizeService(self, device: "o", uuid: "s") -> None:  # noqa: N802,F821
        self._check(device)

    @method()
    def Cancel(self) -> None:  # noqa: N802
        pass


class BlueZ:
    """Events: on_device(path, props) for new/changed devices, on_removed(path)."""

    def __init__(self, bus: MessageBus | None = None, service: str = BLUEZ):
        self.bus = bus
        self.service = service
        self.adapter: str | None = None
        self.devices: dict[str, dict[str, Any]] = {}
        self.on_device: Callable[[str, dict], None] = lambda p, d: None
        self.on_removed: Callable[[str], None] = lambda p: None
        self.on_adapter: Callable[[bool], None] = lambda ok: None
        self.on_powered: Callable[[bool], None] = lambda on: None
        self.powered = False
        self._agent: Agent | None = None

    # -- low level ---------------------------------------------------------
    async def _call(self, path: str, iface: str, member: str, sig: str = "", body=None,
                    timeout: float | None = None) -> list:
        msg = Message(destination=self.service, path=path, interface=iface, member=member,
                      signature=sig, body=body or [])
        coro = self.bus.call(msg)
        reply = await (asyncio.wait_for(coro, timeout) if timeout else coro)
        if reply.message_type == MessageType.ERROR:
            raise BluezError(reply.error_name, reply.body[0] if reply.body else "")
        return reply.body

    async def _set(self, path: str, iface: str, prop: str, value: Variant) -> None:
        await self._call(path, PROPS, "Set", "ssv", [iface, prop, value])

    # -- lifecycle ---------------------------------------------------------
    async def start(self) -> None:
        if self.bus is None:
            self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        self.bus.add_message_handler(self._on_message)
        for rule in (
            f"type='signal',sender='{self.service}',interface='{OM}'",
            f"type='signal',sender='{self.service}',interface='{PROPS}',member='PropertiesChanged'",
            "type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',"
            f"arg0='{self.service}'",
        ):
            await self.bus.call(Message(destination="org.freedesktop.DBus",
                                        path="/org/freedesktop/DBus",
                                        interface="org.freedesktop.DBus", member="AddMatch",
                                        signature="s", body=[rule]))
        await self.refresh()

    async def refresh(self) -> None:
        try:
            (objs,) = await self._call("/", OM, "GetManagedObjects")
        except BluezError as e:
            log.warning("BlueZ unavailable: %s", e)
            self.adapter = None
            self.on_adapter(False)
            return
        objs = unwrap(objs)
        adapters = sorted(p for p, i in objs.items() if ADAPTER in i)
        powered = [p for p in adapters if objs[p][ADAPTER].get("Powered")]
        self.adapter = (powered or adapters or [None])[0]
        self.powered = bool(powered)
        for path, ifaces in objs.items():
            if DEVICE in ifaces:
                self.devices[path] = ifaces[DEVICE]
                self.on_device(path, ifaces[DEVICE])
        self.on_adapter(self.adapter is not None)

    async def register_agent(self, agent: Agent) -> None:
        if self._agent is None:
            self.bus.export(AGENT_PATH, agent)
            self._agent = agent
        try:
            await self._call("/org/bluez", AGENT_MGR, "RegisterAgent", "os",
                             [AGENT_PATH, "KeyboardDisplay"])
            await self._call("/org/bluez", AGENT_MGR, "RequestDefaultAgent", "o", [AGENT_PATH])
        except BluezError as e:
            log.warning("agent registration failed: %s", e)

    async def power_on(self, pairable: bool = True) -> None:
        if not self.adapter:
            return
        for prop in ("Powered", "Pairable") if pairable else ("Powered",):
            try:
                await self._set(self.adapter, ADAPTER, prop, Variant("b", True))
            except BluezError as e:
                log.warning("set %s failed (rfkill?): %s", prop, e)

    async def start_discovery(self) -> None:
        if not self.adapter:
            raise BluezError("org.faction.Error.NoAdapter")
        try:
            # DuplicateData=true keeps RSSI updates flowing for devices already seen.
            await self._call(self.adapter, ADAPTER, "SetDiscoveryFilter", "a{sv}", [{
                "Transport": Variant("s", "auto"),
                "DuplicateData": Variant("b", True),
            }])
        except BluezError as e:
            log.debug("SetDiscoveryFilter: %s", e)
        try:
            await self._call(self.adapter, ADAPTER, "StartDiscovery")
        except BluezError as e:
            if e.name != "org.bluez.Error.InProgress":
                raise

    async def stop_discovery(self) -> None:
        if not self.adapter:
            return
        try:
            await self._call(self.adapter, ADAPTER, "StopDiscovery")
        except BluezError:
            pass

    async def pair(self, path: str) -> None:
        """Pair, trust and connect. Raises BluezError on failure; ``bonded`` is set on the error
        when the bond itself was made, so the caller must not throw it away."""
        try:
            await self._call(path, DEVICE, "Pair", timeout=PAIR_TIMEOUT_S)
        except BluezError as e:
            if e.name != "org.bluez.Error.AlreadyExists":
                raise
        except asyncio.TimeoutError:
            try:
                await self._call(path, DEVICE, "CancelPairing")
            except BluezError:
                pass
            raise BluezError("org.faction.Error.Timeout", "device did not respond")
        # Trusted is what lets the remote reconnect on its own after a reboot (our agent and
        # BlueZ's input plugin refuse untrusted HID reconnects), so a failure here is a failure.
        await self._set(path, DEVICE, "Trusted", Variant("b", True))
        try:
            await self._call(path, DEVICE, "Connect", timeout=PAIR_TIMEOUT_S)
        except asyncio.TimeoutError:
            err = BluezError("org.faction.Error.Timeout", "connect timed out")
            err.bonded = True
            raise err
        except BluezError as e:
            if e.name != "org.bluez.Error.AlreadyConnected":
                e.bonded = True
                raise

    async def remove(self, path: str) -> None:
        if self.adapter:
            try:
                await self._call(self.adapter, ADAPTER, "RemoveDevice", "o", [path])
            except BluezError as e:
                log.debug("RemoveDevice %s: %s", path, e)

    # -- signals -----------------------------------------------------------
    def _on_message(self, msg: Message):
        if msg.message_type != MessageType.SIGNAL:
            return None
        try:
            if msg.interface == OM and msg.member == "InterfacesAdded":
                path, ifaces = msg.body
                ifaces = unwrap(ifaces)
                if DEVICE in ifaces:
                    self.devices[path] = ifaces[DEVICE]
                    self.on_device(path, self.devices[path])
                elif ADAPTER in ifaces and not self.adapter:
                    asyncio.ensure_future(self.refresh())
            elif msg.interface == OM and msg.member == "InterfacesRemoved":
                path, ifaces = msg.body
                if DEVICE in ifaces and path in self.devices:
                    del self.devices[path]
                    self.on_removed(path)
                elif ADAPTER in ifaces and path == self.adapter:
                    self.adapter = None
                    self.on_adapter(False)
                    asyncio.ensure_future(self.refresh())
            elif msg.interface == PROPS and msg.member == "PropertiesChanged":
                iface, changed, invalidated = msg.body
                if iface == ADAPTER and msg.path == self.adapter:
                    changed = unwrap(changed)
                    if "Powered" in changed:
                        self.powered = bool(changed["Powered"])
                        log.info("adapter %s powered %s", msg.path, "on" if self.powered else "off")
                        self.on_powered(self.powered)
                elif iface == DEVICE:
                    d = self.devices.setdefault(msg.path, {})
                    d.update(unwrap(changed))
                    for k in invalidated:
                        d.pop(k, None)
                    self.on_device(msg.path, d)
            elif msg.member == "NameOwnerChanged":
                _, _, new = msg.body
                self.devices.clear()
                if new:  # bluetoothd (re)started: re-read objects, re-register our agent
                    asyncio.ensure_future(self.refresh())
                    if self._agent:
                        asyncio.ensure_future(self.register_agent(self._agent))
                else:
                    self.adapter = None
                    self.on_adapter(False)
        except Exception:  # never let a malformed signal kill the bus loop
            log.exception("bad BlueZ signal %s.%s", msg.interface, msg.member)
        return None
