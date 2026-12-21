from urllib.parse import unquote

import pytest
from aiohttp import WSServerHandshakeError

from faction.remote.hub import Hub
from faction.remote.server import make_local_app, make_phone_app
from faction.remote.tokens import PairingStore

pytestmark = pytest.mark.asyncio


@pytest.fixture
def store(tmp_path):
    return PairingStore(tmp_path / "clients.json")


@pytest.fixture
def hub(backend):
    return Hub(backend, device_name="TV")


async def test_index_and_static(aiohttp_client, hub, store):
    c = await aiohttp_client(make_phone_app(hub, store))
    r = await c.get("/")
    assert r.status == 200 and "F4CTi0N Remote" in await r.text()
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert (await c.get("/static/app.js")).status == 200
    r = await c.get("/install?url=alice/x", allow_redirects=False)
    assert r.status == 302 and unquote(r.headers["Location"]) == "/#install=alice/x"


async def test_unpaired_rejected(aiohttp_client, hub, store):
    c = await aiohttp_client(make_phone_app(hub, store))
    ws = await c.ws_connect("/ws?token=bad")
    assert (await ws.receive_json())["error"] == "unpaired"
    await ws.receive()
    assert ws.close_code == 4401
    assert hub.clients == set()


async def test_pair_then_reconnect_with_key(aiohttp_client, hub, store, backend):
    c = await aiohttp_client(make_phone_app(hub, store))
    ws = await c.ws_connect(f"/ws?token={store.token}&name=Pixel")
    paired = await ws.receive_json()
    assert paired["t"] == "paired"
    assert (await ws.receive_json())["t"] == "hello"
    assert (await ws.receive_json())["t"] == "profiles"
    await ws.send_json({"t": "action", "a": "down"})
    await ws.send_json({"t": "ping"})
    assert (await ws.receive_json()) == {"t": "pong"}
    assert backend.calls == [("action", "down")]
    await ws.close()
    store.rotate()  # QR reopened: old token dead, key still works
    ws = await c.ws_connect(f"/ws?key={paired['key']}")
    assert (await ws.receive_json())["t"] == "hello"
    assert [x.name for x in hub.clients] == ["Pixel"]
    await ws.close()


async def test_cross_origin_ws_refused(aiohttp_client, hub, store):
    c = await aiohttp_client(make_phone_app(hub, store))
    with pytest.raises(WSServerHandshakeError):
        await c.ws_connect(f"/ws?token={store.token}", headers={"Origin": "https://evil.example"})


async def test_local_api(aiohttp_client, hub, backend):
    c = await aiohttp_client(make_local_app(hub, pairing=lambda rotate: {
        "url": "https://1.2.3.4:7380/?t=x", "token": "x", "qr_png_base64": ""}))
    ws = await c.ws_connect("/api?name=myapp")
    assert (await ws.receive_json())["t"] == "hello"
    await ws.send_json({"t": "subscribe"})
    assert (await ws.receive_json())["t"] == "subscribed"
    await ws.send_json({"t": "text", "s": "hi"})
    await ws.send_json({"t": "ping"})
    await ws.receive_json()
    assert backend.calls == [("text", "hi")]
    await ws.close()
    with pytest.raises(WSServerHandshakeError):
        await c.ws_connect("/api", headers={"Origin": "https://random-site.example"})
    ws = await c.ws_connect("/api", headers={"Origin": "chrome-extension://abcdef"})
    await ws.close()
    r = await c.get("/pairing.json")
    assert (await r.json())["token"] == "x"
    assert (await c.get("/pairing.json", headers={"Origin": "https://x.example"})).status == 404
    assert (await c.get("/qr.png")).status == 503


async def test_access_log_leaves_out_the_key(aiohttp_server, aiohttp_client, hub, store, caplog):
    from faction.remote.service import PathOnlyAccessLogger
    srv = await aiohttp_server(make_phone_app(hub, store), access_log_class=PathOnlyAccessLogger)
    c = await aiohttp_client(srv)
    with caplog.at_level("INFO", logger="aiohttp.access"):
        await c.get("/?key=SECRETKEY123")
        await c.close()                 # the access line is written as the connection finishes
    lines = [r.getMessage() for r in caplog.records if r.name == "aiohttp.access"]
    assert lines and all("SECRETKEY123" not in l for l in lines)
