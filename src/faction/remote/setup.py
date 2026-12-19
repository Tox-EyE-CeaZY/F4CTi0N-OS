"""First-time Wi-Fi setup page for phones on the TV's setup hotspot.

Plain HTTP (no token, no TLS: the phone has just joined the TV's own WPA hotspot and nothing has
been paired yet) on SETUP_PORT. Every request is refused unless org.faction.Network reports the
hotspot as active AND the phone's address is inside the hotspot subnet.
"""
import asyncio
import ipaddress
import json
import logging
from pathlib import Path

from aiohttp import web

from faction.common import bus as lbus

log = logging.getLogger("faction.remote.setup")

SETUP_PORT = 7379
HOTSPOT_NET = ipaddress.ip_network("10.42.0.0/24")
CONNECT_TIMEOUT = 45


class Network:
    """No-op implementation; also the interface (org.faction.Network, system bus)."""

    async def state(self) -> dict:
        return {}

    async def scan(self) -> list[dict]:
        return []

    async def connect(self, ssid: str, password: str, hidden: bool) -> dict:
        return {"ok": False, "message": "network service unavailable"}


class DBusNetwork(Network):
    def __init__(self, bus):
        self._bus = bus
        self._iface = None

    async def _net(self):
        if self._iface is None:
            try:
                self._iface = await lbus.proxy("Network", self._bus)
            except Exception as e:
                log.info("org.faction.Network unavailable: %s", e)
                return None
        return self._iface

    async def _json(self, method, *args, default):
        net = await self._net()
        if net is None:
            return default
        try:
            return json.loads(await getattr(net, "call_" + method)(*args))
        except Exception as e:
            log.warning("Network.%s failed: %s", method, e)
            self._iface = None
            return default

    async def state(self):
        v = await self._json("state", default={})
        return v if isinstance(v, dict) else {}

    async def scan(self):
        v = await self._json("scan", default=[])
        return v if isinstance(v, list) else []

    async def connect(self, ssid, password, hidden):
        v = await self._json("connect", ssid, password, hidden,
                             default={"ok": False, "message": "network service unavailable"})
        return v if isinstance(v, dict) else {"ok": False, "message": "bad reply"}


def make_setup_app(network: Network, static_dir: Path, subnet=HOTSPOT_NET) -> web.Application:
    from .server import _headers

    @web.middleware
    async def gate(request, handler):
        try:
            peer = ipaddress.ip_address((request.remote or "").split("%")[0])
        except ValueError:
            raise web.HTTPForbidden()
        if peer not in subnet:
            raise web.HTTPForbidden(text="setup is only available on the TV's setup Wi-Fi")
        if not (await network.state()).get("hotspot"):
            raise web.HTTPNotFound(text="setup is not active")
        return await handler(request)

    app = web.Application(middlewares=[gate, _headers], client_max_size=8 * 1024)

    async def root(_r):
        raise web.HTTPFound("/setup")

    async def page(_r):
        return web.FileResponse(static_dir / "setup.html")

    async def networks(_r):
        out = []
        for n in await network.scan():
            if isinstance(n, dict) and isinstance(n.get("ssid"), str) and n["ssid"]:
                out.append({"ssid": n["ssid"][:64], "signal": int(n.get("signal") or 0),
                            "secure": bool(n.get("secure")), "known": bool(n.get("known"))})
        out.sort(key=lambda n: (not n["known"], -n["signal"]))
        return web.json_response(out)

    async def connect(request):
        if request.headers.get("Origin") and request.headers["Origin"].split("://")[-1] != request.host:
            raise web.HTTPForbidden(text="bad origin")
        try:
            body = await request.json()
            ssid, pw = body["ssid"], body.get("password", "")
            hidden = bool(body.get("hidden", False))
            if not isinstance(ssid, str) or not 0 < len(ssid.encode()) <= 32 \
                    or not isinstance(pw, str) or len(pw) > 63:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return web.json_response({"ok": False, "message": "invalid network or password"}, status=400)
        try:
            res = await asyncio.wait_for(network.connect(ssid, pw, hidden), CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            res = {"ok": False, "message": "timed out, check the TV"}
        return web.json_response({"ok": bool(res.get("ok")), "message": str(res.get("message", ""))[:200]})

    app.router.add_get("/", root)
    app.router.add_get("/setup", page)
    app.router.add_get("/setup/networks", networks)
    app.router.add_post("/setup/connect", connect)
    app.router.add_static("/static/", static_dir, show_index=False)
    return app
