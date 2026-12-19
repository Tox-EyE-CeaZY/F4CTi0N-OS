"""aiohttp apps: phone app (HTTPS/WSS :7380) and local API (HTTP/WS 127.0.0.1:7381)."""
import json
import logging
from pathlib import Path
from urllib.parse import quote, urlsplit

from aiohttp import WSMsgType, web

from .hub import Client, Hub
from .tokens import PairingStore

log = logging.getLogger("faction.remote.server")
STATIC = Path(__file__).parent / "static"
MAX_MSG = 16 * 1024

_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; "
                               "connect-src 'self'; style-src 'self'; script-src 'self'; "
                               "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


@web.middleware
async def _headers(request, handler):
    resp = await handler(request)
    for k, v in _SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


async def _pump(ws: web.WebSocketResponse, hub: Hub, client: Client) -> None:
    await hub.attach(client)
    try:
        async for m in ws:
            if m.type == WSMsgType.TEXT:
                reply = await hub.handle_raw(client, m.data)
                if reply is not None:
                    await ws.send_json(reply)
            elif m.type == WSMsgType.ERROR:
                break
    finally:
        await hub.detach(client)


def _same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    if not origin:
        return True  # non-browser client; still needs token/key
    return urlsplit(origin).netloc == request.host


# ---------------------------------------------------------------- phone app
def make_phone_app(hub: Hub, store: PairingStore, static_dir: Path = STATIC) -> web.Application:
    app = web.Application(middlewares=[_headers], client_max_size=MAX_MSG)

    async def index(_request):
        return web.FileResponse(static_dir / "index.html")

    async def install_link(request):
        # Lets an app's README carry a link/QR like https://<tv>:7380/install?url=owner/repo
        url = request.query.get("url") or request.query.get("src") or ""
        raise web.HTTPFound("/#install=" + quote(url, safe=""))

    async def ws_handler(request):
        if not _same_origin(request):
            raise web.HTTPForbidden(text="bad origin")
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_MSG)
        await ws.prepare(request)
        q = request.query
        rec = store.check_key(q.get("key"))
        if rec is not None:
            store.touch()
            client = Client(send=ws.send_json, name=rec["name"], kind="phone", id=rec["id"])
        elif store.check_token(q.get("token")):
            cid, key = store.register(q.get("name", "Phone"))
            client = Client(send=ws.send_json, name=store_name(store, cid), kind="phone", id=cid)
            await ws.send_json({"t": "paired", "id": cid, "key": key})
        else:
            await ws.send_json({"t": "error", "error": "unpaired",
                                "message": "Scan the QR code on the TV again"})
            await ws.close(code=4401, message=b"unpaired")
            return ws
        await _pump(ws, hub, client)
        return ws

    app.router.add_get("/", index)
    app.router.add_get("/install", install_link)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static/", static_dir, show_index=False)
    return app


def store_name(store: PairingStore, cid: str) -> str:
    return next((c["name"] for c in store.list() if c["id"] == cid), "Phone")


# ---------------------------------------------------------------- local API
def make_local_app(hub: Hub, allowed_origin=None, pairing=None) -> web.Application:
    """No auth, bound to loopback. Browsers attach an Origin header, so arbitrary websites open
    in the TV browser are refused unless ``allowed_origin(origin)`` says yes (shell, browser
    extension, installed web apps). Native apps send no Origin and are allowed.

    ``pairing`` (optional) is a callable returning PairingInfo dict for /pairing.json & /qr.png.
    """
    allowed_origin = allowed_origin or default_origin_check
    app = web.Application(middlewares=[_headers], client_max_size=MAX_MSG)

    async def api(request):
        origin = request.headers.get("Origin")
        if origin and not allowed_origin(origin):
            raise web.HTTPForbidden(text="origin not allowed")
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=MAX_MSG)
        await ws.prepare(request)
        name = request.query.get("name") or origin or "local"
        await _pump(ws, hub, Client(send=ws.send_json, name=name[:60], kind="local"))
        return ws

    async def pairing_json(request):
        if pairing is None or request.headers.get("Origin"):
            raise web.HTTPNotFound()
        info = pairing(rotate=request.query.get("rotate") == "1")
        return web.json_response({k: v for k, v in info.items() if k != "qr_png_base64"})

    async def qr_png(request):
        if pairing is None:
            raise web.HTTPNotFound()
        import base64
        info = pairing(rotate=False)
        if not info.get("qr_png_base64"):
            raise web.HTTPServiceUnavailable(text="QR rendering unavailable")
        return web.Response(body=base64.b64decode(info["qr_png_base64"]), content_type="image/png")

    app.router.add_get("/api", api)
    app.router.add_get("/pairing.json", pairing_json)
    app.router.add_get("/qr.png", qr_png)
    return app


def default_origin_check(origin: str) -> bool:
    u = urlsplit(origin)
    if u.scheme == "chrome-extension" or origin == "file://":
        return True
    return u.scheme in ("http", "https") and u.hostname in ("127.0.0.1", "localhost", "::1")


def installed_web_origins(apps_db: Path) -> set[str]:
    """Origins of installed `web` apps (apps.json written by faction-pkg)."""
    try:
        data = json.loads(Path(apps_db).read_text())
    except (OSError, ValueError):
        return set()
    apps = data.values() if isinstance(data, dict) else data if isinstance(data, list) else []
    out = set()
    for a in apps:
        if isinstance(a, dict) and a.get("type") == "web":
            u = urlsplit(str(a.get("entry", "")))
            if u.scheme in ("http", "https") and u.netloc:
                out.add(f"{u.scheme}://{u.netloc}")
    return out
