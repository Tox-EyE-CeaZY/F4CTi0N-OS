import ipaddress

import pytest

from faction.remote.server import STATIC
from faction.remote.setup import Network, make_setup_app

pytestmark = pytest.mark.asyncio
LOOP = ipaddress.ip_network("127.0.0.0/8")


class FakeNet(Network):
    def __init__(self, hotspot=True):
        self.hotspot = hotspot
        self.calls = []

    async def state(self): return {"hotspot": "F4CTi0N-Setup-AB12"} if self.hotspot else {"hotspot": None}
    async def scan(self):
        return [{"ssid": "Weak", "signal": 20, "secure": True, "known": False},
                {"ssid": "Home", "signal": 70, "secure": True, "known": True},
                {"ssid": "", "signal": 99}, "junk"]
    async def connect(self, ssid, pw, hidden):
        self.calls.append((ssid, pw, hidden))
        return {"ok": pw == "hunter22", "message": "bad password" if pw != "hunter22" else "ok"}


async def test_setup_flow(aiohttp_client):
    net = FakeNet()
    c = await aiohttp_client(make_setup_app(net, STATIC, subnet=LOOP))
    r = await c.get("/", allow_redirects=False)
    assert r.headers["Location"] == "/setup"
    assert "Wi-Fi" in await (await c.get("/setup")).text()
    assert (await c.get("/static/setup.js")).status == 200
    nets = await (await c.get("/setup/networks")).json()
    assert [n["ssid"] for n in nets] == ["Home", "Weak"]  # saved first, empty/junk dropped
    r = await (await c.post("/setup/connect", json={"ssid": "Home", "password": "nope"})).json()
    assert r == {"ok": False, "message": "bad password"}
    r = await (await c.post("/setup/connect", json={"ssid": "Home", "password": "hunter22"})).json()
    assert r["ok"] is True
    assert (await c.post("/setup/connect", json={"ssid": "x" * 40})).status == 400
    assert (await c.post("/setup/connect", data="nonsense")).status == 400
    assert (await c.post("/setup/connect", json={"ssid": "Home"},
                         headers={"Origin": "http://evil.example"})).status == 403
    assert net.calls == [("Home", "nope", False), ("Home", "hunter22", False)]


async def test_refused_without_hotspot(aiohttp_client):
    c = await aiohttp_client(make_setup_app(FakeNet(hotspot=False), STATIC, subnet=LOOP))
    assert (await c.get("/setup")).status == 404
    assert (await c.post("/setup/connect", json={"ssid": "a"})).status == 404


async def test_refused_outside_hotspot_subnet(aiohttp_client):
    c = await aiohttp_client(make_setup_app(FakeNet(), STATIC))  # default 10.42.0.0/24
    assert (await c.get("/setup")).status == 403
    assert (await c.get("/setup/networks")).status == 403
