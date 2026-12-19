import json

import pytest

from faction.remote.accounts import Accounts
from faction.remote.hub import Client, Hub

pytestmark = pytest.mark.asyncio


class Sink:
    def __init__(self): self.msgs = []
    async def __call__(self, m): self.msgs.append(m)
    def types(self): return [m["t"] for m in self.msgs]


def client(kind="phone", name="p"):
    s = Sink()
    return Client(send=s, name=name, kind=kind), s


@pytest.fixture
def hub(backend):
    return Hub(backend, device_name="Living Room")


async def test_hello_and_actions(hub, backend):
    c, s = client()
    await hub.attach(c)
    assert s.msgs[0] == {"t": "hello", "tv": "Living Room", "osk": False}
    assert await hub.handle(c, {"t": "action", "a": "select"}) is None
    assert (await hub.handle(c, {"t": "action", "a": "rm -rf"}))["t"] == "error"
    await hub.handle(c, {"t": "pointer", "dx": 12, "dy": -3.7})
    await hub.handle(c, {"t": "pointer", "dx": 99999, "dy": 0})
    await hub.handle(c, {"t": "scroll", "dx": 0, "dy": -2})
    await hub.handle(c, {"t": "click", "b": "left"})
    await hub.handle(c, {"t": "key", "k": "BackSpace"})
    await hub.handle(c, {"t": "text", "s": "héllo\x07"})
    assert backend.calls == [("action", "select"), ("pointer", 12, -3), ("pointer", 2000, 0),
                             ("scroll", 0, -2), ("click", "left"), ("key", "BackSpace"),
                             ("text", "héllo")]


async def test_bad_input(hub, backend):
    c, _ = client()
    assert (await hub.handle_raw(c, "nope"))["t"] == "error"
    assert (await hub.handle_raw(c, "[1]"))["t"] == "error"
    assert (await hub.handle_raw(c, json.dumps({"t": "pointer", "dx": "x", "dy": 1})))["t"] == "error"
    assert (await hub.handle_raw(c, json.dumps({"t": "text", "s": ""})))["t"] == "error"
    assert (await hub.handle_raw(c, json.dumps({"t": "key", "k": "F13"})))["t"] == "error"
    assert (await hub.handle_raw(c, json.dumps({"t": "wat"})))["t"] == "error"
    assert backend.calls == []


async def test_phone_cannot_subscribe_or_set_osk(hub):
    c, _ = client()
    assert (await hub.handle(c, {"t": "subscribe"}))["t"] == "error"
    assert (await hub.handle(c, {"t": "osk", "open": True}))["t"] == "error"
    assert hub.osk["open"] is False


async def test_osk_broadcast_and_owner_routing(hub, backend):
    phone, ps = client()
    browser, bs = client("local", "browser")
    await hub.attach(phone)
    await hub.attach(browser)
    await hub.handle(browser, {"t": "osk", "open": True, "value": "ab", "hint": "Search"})
    assert ps.msgs[-1] == {"t": "osk", "open": True, "value": "ab", "hint": "Search", "mode": "text"}
    assert "osk" not in bs.types()  # only phones get OSK state
    await hub.handle(phone, {"t": "text", "s": "c"})
    await hub.handle(phone, {"t": "key", "k": "Enter"})
    assert bs.msgs[-2:] == [{"t": "text", "s": "c"}, {"t": "key", "k": "Enter"}]
    assert backend.calls == []  # went to the owner, not inputd
    # late-joining phone sees the open keyboard immediately
    late, ls = client(name="late")
    await hub.attach(late)
    assert ls.types() == ["hello", "osk", "profiles"]
    # owner disconnect closes the OSK for phones and routes text to inputd again
    await hub.detach(browser)
    assert ps.msgs[-1]["open"] is False
    await hub.handle(phone, {"t": "text", "s": "d"})
    assert backend.calls == [("text", "d")]


async def test_dbus_osk_has_no_owner(hub, backend):
    phone, ps = client()
    await hub.attach(phone)
    await hub.set_osk(True, "", "Wi-Fi password")  # shell OSKChanged signal
    assert ps.msgs[-1]["hint"] == "Wi-Fi password"
    await hub.handle(phone, {"t": "text", "s": "x"})
    assert backend.calls == [("text", "x")]


async def test_subscribe_receives_actions(hub):
    app, s = client("local")
    await hub.attach(app)
    assert (await hub.handle(app, {"t": "subscribe"}))["t"] == "subscribed"
    await hub.publish_action("up", "remote:aa:bb")
    assert s.msgs[-1] == {"t": "action", "a": "up", "src": "remote:aa:bb"}


async def test_install(hub):
    got = []
    hub.on_install = lambda url, who: got.append((url, who))
    c, _ = client(name="Pixel")
    r = await hub.handle(c, {"t": "install", "url": "alice/tubeviewer"})
    assert r["ok"] and got == [("https://github.com/alice/tubeviewer", "Pixel")]
    r = await hub.handle(c, {"t": "install", "url": "http://evil"})
    assert r == {"t": "install", "ok": False, "error": r["error"]} and len(got) == 1


async def test_dead_client_does_not_break_broadcast(hub):
    async def boom(_m): raise ConnectionResetError
    dead = Client(send=boom, name="dead")
    ok, s = client()
    hub.clients.update({dead, ok})
    await hub.set_osk(True)
    assert s.msgs[-1]["open"] is True


class FakeAccounts(Accounts):
    def __init__(self):
        self.profiles = [{"user": "p1", "name": "Maven", "accent": "#6aa8ff", "has_pin": False,
                          "linked_devices": ["bt:aa"]},
                         {"user": "p2", "name": "Kid", "has_pin": True}]
        self.cur = "p1"
        self.switched = []

    async def list_profiles(self): return self.profiles
    async def active(self): return self.cur
    async def request_switch(self, user):
        self.switched.append(user)
        return True


async def test_profiles_on_attach_and_switch(backend):
    acc = FakeAccounts()
    hub = Hub(backend, accounts=acc)
    c, s = client()
    await hub.attach(c)
    snap = s.msgs[-1]
    assert snap["t"] == "profiles" and snap["active"] == "p1"
    assert "linked_devices" not in snap["profiles"][0]  # device ids are not sent to phones
    r = await hub.handle(c, {"t": "switch_profile", "user": "p2"})
    assert r == {"t": "switch_profile", "ok": True, "user": "p2"} and acc.switched == ["p2"]
    r = await hub.handle(c, {"t": "switch_profile", "user": "root"})
    assert r["ok"] is False and acc.switched == ["p2"]
    acc.cur = "p2"
    await hub.refresh_profiles()
    assert s.msgs[-1]["active"] == "p2"


async def test_profiles_service_down(backend):
    class Broken(Accounts):
        async def list_profiles(self): raise RuntimeError("down")
    hub = Hub(backend, accounts=Broken())
    c, s = client()
    await hub.attach(c)
    assert s.msgs[-1] == {"t": "profiles", "active": "", "profiles": []}


async def test_secret_osk_never_echoes_value(hub):
    c, s = client()
    await hub.attach(c)
    await hub.set_osk(True, "1234", "PIN for Kid", mode="pin")
    assert s.msgs[-1] == {"t": "osk", "open": True, "value": "", "hint": "PIN for Kid", "mode": "pin"}
    await hub.set_osk(True, "x", "", mode="bogus")
    assert s.msgs[-1]["mode"] == "text"
