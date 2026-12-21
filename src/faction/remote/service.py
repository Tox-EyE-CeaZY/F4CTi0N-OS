"""faction-remote service: web servers + org.faction.Remote.

Device-level (docs/USERS.md §4): runs once per machine as the `faction` system user on the system
bus and survives profile switches. Phones pair to the TV; state lives in /var/lib/faction/remote/.
"""
import argparse
import asyncio
import json
import logging
import os
import signal
from pathlib import Path

from aiohttp import web
from aiohttp.abc import AbstractAccessLogger

from faction.common import bus as lbus
from faction.common import paths, settings

from . import LOCAL_PORT, PHONE_PORT
from .accounts import DBusAccounts
from .backend import DBusInputBackend, InputBackend
from .hub import Hub
from .qr import qr_png_base64
from .setup import SETUP_PORT, DBusNetwork, Network, make_setup_app
from .server import STATIC, default_origin_check, installed_web_origins, make_local_app, make_phone_app
from .tls import cert_covers, ensure_cert, local_ip, server_context
from .tokens import PairingStore

log = logging.getLogger("faction.remote")


class PathOnlyAccessLogger(AbstractAccessLogger):
    """Access log without query strings: the phone connects to /ws?key=<access key>, and the
    default log line would write that key into the system journal."""

    def log(self, request, response, time):
        self.logger.info("%s %s %s %s %.3fs", request.remote, request.method, request.path,
                         response.status, time)

REMOTE_DIR = Path(os.environ.get("FACTION_REMOTE_DIR", paths.STATE / "remote"))
_tasks: set = set()


def _spawn(coro) -> None:
    t = asyncio.ensure_future(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


class RemoteController:
    """Glue between hub, pairing store and the D-Bus interface (no I/O of its own)."""

    def __init__(self, hub: Hub, store: PairingStore, port: int = PHONE_PORT, host_ip=local_ip,
                 on_ip=None):
        self.hub, self.store, self.port, self._host_ip = hub, store, port, host_ip
        self.on_ip = on_ip  # called with the LAN IP before each QR, to keep the cert in step

    def url(self) -> str:
        ip = self._host_ip()
        if self.on_ip:
            try:
                self.on_ip(ip)
            except Exception as e:  # never let cert trouble block the QR
                log.warning("cert refresh failed: %s", e)
        host = f"[{ip}]" if ":" in ip else ip
        return f"https://{host}:{self.port}/?t={self.store.token}"

    def pairing_info(self, rotate: bool = True) -> dict:
        if rotate or not self.store.check_token(self.store.token):
            self.store.rotate()
        url = self.url()
        return {"url": url, "token": self.store.token, "qr_png_base64": qr_png_base64(url)}

    def clients(self) -> list[dict]:
        online = {c.id for c in self.hub.phones()}
        out = [dict(c, online=c["id"] in online) for c in self.store.list()]
        out += [dict(c.info(), online=True) for c in self.hub.clients if c.kind == "local"]
        return out


def _dbus_interface(ctl: RemoteController):
    from dbus_fast.service import ServiceInterface, method, signal as dsignal

    class RemoteInterface(ServiceInterface):
        def __init__(self):
            super().__init__("org.faction.Remote")

        @method()
        def PairingInfo(self) -> 's':
            return json.dumps(ctl.pairing_info(rotate=True))

        @method()
        def Clients(self) -> 's':
            return json.dumps(ctl.clients())

        @method()
        def ForgetClient(self, client_id: 's') -> 'b':
            return ctl.store.forget(client_id)

        @method()
        def SetBrowserActive(self, active: 'b'):
            _spawn(ctl.hub.set_browser_active(active))

        @method()
        def SetOSK(self, open_: 'b', value: 's', hint: 's', mode: 's'):
            """Shell/greeter/browser: a TV keyboard opened/changed/closed. mode: text|search|url|
            email|number|password|pin (secret modes never echo the value to phones)."""
            _spawn(ctl.hub.set_osk(open_, value, hint, mode=mode))

        @dsignal()
        def ClientConnected(self, name) -> 's':
            return name

        @dsignal()
        def ClientDisconnected(self, name) -> 's':
            return name

        @dsignal()
        def InstallRequested(self, url, client) -> 'ss':
            return [url, client]

    return RemoteInterface()


async def _watch_accounts(bus, hub: Hub) -> None:
    """Refresh phones on org.faction.Accounts ActiveChanged/ProfilesChanged.
    A match rule (not a proxy) so it works even if Accounts starts later."""
    from dbus_fast import Message, MessageType

    rule = "type='signal',interface='org.faction.Accounts'"
    await bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                           interface="org.freedesktop.DBus", member="AddMatch",
                           signature="s", body=[rule]))

    def handler(msg):
        if (msg.message_type == MessageType.SIGNAL and msg.interface == "org.faction.Accounts"
                and msg.member in ("ActiveChanged", "ProfilesChanged")):
            _spawn(hub.refresh_profiles())
        return None

    bus.add_message_handler(handler)


async def run(phone_port: int, local_port: int, use_dbus: bool = True) -> None:
    REMOTE_DIR.mkdir(parents=True, exist_ok=True)
    conf = settings.load()
    if not conf.get("remote.phone_enabled", True):
        log.info("phone remote disabled in settings; local API only")
    store = PairingStore(REMOTE_DIR / "clients.json")

    bus = iface = None
    network = Network()
    hub = Hub(InputBackend(), device_name=conf.get("device_name", "F4CTi0N OS"))
    if use_dbus:
        try:
            bus = await lbus.connect("Remote")  # system bus (common/bus.py)
            hub.backend = DBusInputBackend(
                bus, on_action=lambda a, dev: _spawn(hub.publish_action(a, dev)))
            hub.accounts = DBusAccounts(bus)
            network = DBusNetwork(bus)
            await hub.backend.connect()
        except Exception as e:
            log.warning("no session bus (%s); input will only be logged", e)
            bus = None

    ctl = RemoteController(hub, store, port=phone_port)
    if bus is not None:
        iface = _dbus_interface(ctl)
        bus.export("/org/faction/Remote", iface)
        await bus.request_name("org.faction.Remote")
        await _watch_accounts(bus, hub)

    def on_install(url, client):
        log.info("install requested by %s: %s", client, url)
        if iface:
            iface.InstallRequested(url, client)

    def on_clients(event, client):
        if iface and client.kind == "phone":
            (iface.ClientConnected if event == "connected" else iface.ClientDisconnected)(client.name)

    hub.on_install, hub.on_clients = on_install, on_clients

    def origin_ok(origin: str) -> bool:
        return default_origin_check(origin) or origin in installed_web_origins(paths.APPS_DB)

    runners = []
    local = web.AppRunner(make_local_app(hub, origin_ok, ctl.pairing_info),
                          access_log_class=PathOnlyAccessLogger)
    await local.setup()
    await web.TCPSite(local, "127.0.0.1", local_port).start()
    runners.append(local)
    # First-time Wi-Fi setup: plain HTTP, self-gated on Network.State().hotspot + 10.42.0.0/24.
    setup = web.AppRunner(make_setup_app(network, STATIC), access_log=None)
    await setup.setup()
    await web.TCPSite(setup, None, SETUP_PORT).start()
    runners.append(setup)
    if conf.get("remote.phone_enabled", True):
        cert, key = ensure_cert(REMOTE_DIR)
        tls = server_context(cert, key)

        def refresh_cert(ip: str) -> None:
            # Wi-Fi usually connects after this service starts: re-issue the cert for the new
            # address and load it into the live context (applies to new connections).
            if not cert_covers(cert, ip):
                log.info("LAN address is now %s; re-issuing phone certificate", ip)
                ensure_cert(REMOTE_DIR, ip=ip)
                tls.load_cert_chain(cert, key)

        ctl.on_ip = refresh_cert
        phone = web.AppRunner(make_phone_app(hub, store), access_log_class=PathOnlyAccessLogger)
        await phone.setup()
        await web.TCPSite(phone, None, phone_port, ssl_context=tls).start()
        runners.append(phone)
        log.info("phone remote at %s", ctl.url())

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, stop.set)
    await stop.wait()
    for r in runners:
        await r.cleanup()
    if bus:
        bus.disconnect()


def main(argv=None) -> None:
    conf = settings.load()
    p = argparse.ArgumentParser(prog="faction-remote", description="F4CTi0N phone remote")
    p.add_argument("--port", type=int, default=int(conf.get("remote.port", PHONE_PORT)))
    p.add_argument("--local-port", type=int, default=LOCAL_PORT)
    p.add_argument("--no-dbus", action="store_true", help="log input instead of using inputd")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(name)s: %(message)s")
    asyncio.run(run(a.port, a.local_port, use_dbus=not a.no_dbus))
