"""Persisted Jellyfin servers/sessions in ~/.config/faction/jellyfin.json.

{"device_id": "...", "active": "<server id>",
 "servers": {"<server id>": {"name", "address", "user_id", "user_name", "token"}}}
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from ..common import paths


def _file() -> Path:
    return paths.JELLYFIN


def load() -> dict:
    try:
        data = json.loads(_file().read_text())
        if isinstance(data, dict):
            data.setdefault("servers", {})
            return data
    except (OSError, ValueError):
        pass
    return {"servers": {}}


def save(data: dict) -> None:
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.chmod(tmp, 0o600)  # holds access tokens
    tmp.replace(f)


def device_id() -> str:
    data = load()
    if not data.get("device_id"):
        data["device_id"] = uuid.uuid4().hex
        save(data)
    return data["device_id"]


def remember(server_id: str, name: str, address: str, user_id: str, user_name: str, token: str) -> None:
    data = load()
    data["servers"][server_id] = {"name": name, "address": address, "user_id": user_id,
                                  "user_name": user_name, "token": token}
    data["active"] = server_id
    save(data)


def forget(server_id: str) -> None:
    data = load()
    data["servers"].pop(server_id, None)
    if data.get("active") == server_id:
        data["active"] = next(iter(data["servers"]), None)
    save(data)


def active() -> dict | None:
    data = load()
    sid = data.get("active")
    srv = data["servers"].get(sid) if sid else None
    return dict(srv, id=sid) if srv else None
