"""Message hub: validates REMOTE-API messages from phones and local clients and routes them.

Keyboard sync: whoever opens an on-screen keyboard on the TV (the shell's OSK, the browser
overlay's OSK, any local app) announces it with {"t":"osk","open":true,...} on the local socket
or Remote.SetOSK over D-Bus. Every phone then gets the same message and pops its keyboard.
Text typed on a phone goes to the local client that owns the OSK (so it can insert into the
focused field directly, unicode-safe); with no local owner it is injected through inputd.
"""
import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from faction.common.actions import ACTIONS

from .accounts import Accounts
from .backend import BUTTONS, KEYS, InputBackend
from .github import normalize_install_url

log = logging.getLogger("faction.remote.hub")

MAX_TEXT = 4096
MAX_DELTA = 2000
# OSK field kinds; the phone picks a matching keyboard. Secret kinds never echo their value.
OSK_MODES = ("text", "search", "url", "email", "number", "password", "pin")
SECRET_MODES = ("password", "pin")


@dataclass(eq=False)
class Client:
    send: Callable[[dict], Awaitable[None]]
    name: str = "client"
    kind: str = "phone"  # phone | local
    id: str = ""
    subscribed: bool = False
    meta: dict = field(default_factory=dict)

    def info(self) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind}


class Hub:
    def __init__(self, backend: InputBackend, device_name: str = "F4CTi0N OS",
                 on_install: Callable[[str, str], None] | None = None,
                 on_clients: Callable[[str, Client], None] | None = None,
                 accounts: Accounts | None = None):
        self.backend = backend
        self.accounts = accounts or Accounts()
        self.device_name = device_name
        self.on_install = on_install
        self.on_clients = on_clients  # ("connected"|"disconnected", client)
        self.clients: set[Client] = set()
        self.osk = {"open": False, "value": "", "hint": "", "mode": "text"}
        self._osk_owner: Client | None = None
        self.browser_active = False

    # ---- lifecycle -----------------------------------------------------
    async def attach(self, client: Client) -> None:
        self.clients.add(client)
        await self._safe_send(client, {"t": "hello", "tv": self.device_name, "osk": self.osk["open"]})
        if self.osk["open"] and client.kind == "phone":
            await self._safe_send(client, {"t": "osk", **self.osk})
        if client.kind == "phone":
            if self.browser_active:
                await self._safe_send(client, {"t": "browser", "active": True})
            await self._safe_send(client, await self.accounts.snapshot())
        if self.on_clients:
            self.on_clients("connected", client)

    async def detach(self, client: Client) -> None:
        self.clients.discard(client)
        if self._osk_owner is client:
            await self.set_osk(False)
        if self.on_clients:
            self.on_clients("disconnected", client)

    def phones(self) -> list[Client]:
        return [c for c in self.clients if c.kind == "phone"]

    # ---- inbound -------------------------------------------------------
    async def handle_raw(self, client: Client, raw: str) -> dict | None:
        try:
            msg = json.loads(raw)
        except ValueError:
            return _err("invalid json")
        if not isinstance(msg, dict):
            return _err("message must be an object")
        try:
            return await self.handle(client, msg)
        except (TypeError, ValueError) as e:
            return _err(str(e))

    async def handle(self, client: Client, msg: dict) -> dict | None:
        t = msg.get("t")
        if t == "action":
            a = msg.get("a")
            if a not in ACTIONS:
                return _err(f"unknown action {a!r}")
            await self.backend.action(a)
        elif t == "text":
            s = msg.get("s")
            if not isinstance(s, str) or not s or len(s) > MAX_TEXT:
                return _err("text must be a non-empty string")
            s = "".join(ch for ch in s if ch.isprintable() or ch in "\n\t")
            if s and not await self._to_owner(client, {"t": "text", "s": s}):
                await self.backend.text(s)
        elif t == "key":
            k = msg.get("k")
            if k in ("BrowserAddress", "F11"):
                if client.kind != "phone" or not self.browser_active:
                    return _err("browser controls require an open browser")
                await self.backend.key(k)
                return None
            if k not in KEYS:
                return _err(f"unknown key {k!r}")
            if not await self._to_owner(client, {"t": "key", "k": k}):
                await self.backend.key(k)
        elif t == "pointer":
            await self.backend.pointer(_int(msg.get("dx")), _int(msg.get("dy")))
        elif t == "scroll":
            await self.backend.scroll(_int(msg.get("dx")), _int(msg.get("dy")))
        elif t == "click":
            b = msg.get("b", "left")
            if b not in BUTTONS:
                return _err(f"unknown button {b!r}")
            await self.backend.click(b)
        elif t == "install":
            try:
                url = normalize_install_url(str(msg.get("url", "")))
            except ValueError as e:
                return {"t": "install", "ok": False, "error": str(e)}
            if self.on_install:
                self.on_install(url, client.name)
            return {"t": "install", "ok": True, "url": url,
                    "message": "Confirm the install on the TV"}
        elif t == "switch_profile":
            user = msg.get("user")
            snap = await self.accounts.snapshot()
            if not isinstance(user, str) or user not in {p.get("user") for p in snap["profiles"]}:
                return {"t": "switch_profile", "ok": False, "error": "unknown profile"}
            ok = await self.accounts.request_switch(user)
            return {"t": "switch_profile", "ok": ok, "user": user}
        elif t == "ping":
            return {"t": "pong"}
        elif t == "subscribe":
            if client.kind != "local":
                return _err("subscribe is local-only")
            client.subscribed = True
            return {"t": "subscribed"}
        elif t == "osk":
            if client.kind != "local":
                return _err("osk state can only be set by the TV")
            await self.set_osk(bool(msg.get("open")), msg.get("value", ""), msg.get("hint", ""),
                               owner=client, mode=msg.get("mode", "text"))
        else:
            return _err(f"unknown message type {t!r}")
        return None

    # ---- outbound ------------------------------------------------------
    async def set_osk(self, open_: bool, value: str = "", hint: str = "",
                      owner: Client | None = None, mode: str = "text") -> None:
        """Called by local clients / D-Bus SetOSK when a TV keyboard opens, changes or closes."""
        mode = mode if mode in OSK_MODES else "text"
        value = value if isinstance(value, str) and mode not in SECRET_MODES else ""
        hint = hint if isinstance(hint, str) else ""
        self.osk = {"open": open_, "value": value[:MAX_TEXT], "hint": hint[:100], "mode": mode}
        if open_:
            self._osk_owner = owner
        elif owner is None or owner is self._osk_owner:
            self._osk_owner = None
        await self._broadcast(self.phones(), {"t": "osk", **self.osk})

    async def set_browser_active(self, active: bool) -> None:
        if self.browser_active != active:
            self.browser_active = active
            await self._broadcast(self.phones(), {"t": "browser", "active": active})

    async def refresh_profiles(self) -> None:
        """Accounts.ActiveChanged / ProfilesChanged -> push the new list to phones."""
        phones = self.phones()
        if phones:
            await self._broadcast(phones, await self.accounts.snapshot())

    async def publish_action(self, action: str, src: str) -> None:
        await self._broadcast([c for c in self.clients if c.subscribed],
                              {"t": "action", "a": action, "src": src})

    async def _to_owner(self, sender: Client, msg: dict) -> bool:
        owner = self._osk_owner
        if owner is None or owner is sender or owner not in self.clients:
            return False
        return await self._safe_send(owner, msg)

    async def _broadcast(self, targets, msg: dict) -> None:
        if targets:
            await asyncio.gather(*(self._safe_send(c, msg) for c in targets))

    @staticmethod
    async def _safe_send(client: Client, msg: dict) -> bool:
        try:
            await client.send(msg)
            return True
        except Exception as e:  # closed socket etc.
            log.debug("send to %s failed: %s", client.name, e)
            return False


def _err(text: str) -> dict:
    return {"t": "error", "error": text}


def _int(v) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("dx/dy must be numbers")
    return max(-MAX_DELTA, min(MAX_DELTA, int(v)))
