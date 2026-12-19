"""Glue between the persisted store and a ready client (what the shell calls)."""
from __future__ import annotations

from ..common import settings
from . import store
from .client import JellyfinClient


def client_for(server: dict | None = None, transport=None) -> JellyfinClient | None:
    srv = server or store.active()
    if not srv:
        return None
    return JellyfinClient(srv["address"], store.device_id(),
                          settings.load().get("device_name", "F4CTi0N OS"),
                          token=srv.get("token"), user_id=srv.get("user_id"), transport=transport)


def sign_in(address: str, username: str, password: str, transport=None) -> dict:
    c = JellyfinClient(address, store.device_id(), settings.load().get("device_name", "F4CTi0N OS"),
                       transport=transport)
    info = c.public_info()
    res = c.login(username, password)
    store.remember(info["Id"], info.get("ServerName", c.address), c.address,
                   c.user_id, res["User"].get("Name", username), c.token)
    return store.active()


def sign_in_quick_connect(address: str, on_code, transport=None, **kw) -> dict:
    """TV-friendly login: show the 6-digit code; user approves it from phone/web Jellyfin."""
    c = JellyfinClient(address, store.device_id(), settings.load().get("device_name", "F4CTi0N OS"),
                       transport=transport)
    info = c.public_info()
    res = c.quick_connect(on_code, **kw)
    store.remember(info["Id"], info.get("ServerName", c.address), c.address,
                   c.user_id, res["User"].get("Name", ""), c.token)
    return store.active()
