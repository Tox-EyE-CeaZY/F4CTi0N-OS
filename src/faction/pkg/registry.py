"""Installed-apps database: ~/.local/share/faction/apps.json (atomic writes)."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from faction.common import paths


def _db() -> Path:
    return paths.APPS_DB


def load() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(_db().read_text())
        return data.get("apps", {}) if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(apps: dict[str, dict[str, Any]]) -> None:
    db = _db()
    db.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=db.parent, prefix=".apps.", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump({"version": 1, "apps": apps}, f, indent=2, sort_keys=True)
    os.chmod(tmp, 0o644)  # every profile reads it
    os.replace(tmp, db)


def get(app_id: str) -> dict[str, Any] | None:
    return load().get(app_id)


def put(entry: dict[str, Any]) -> None:
    apps = load()
    entry = dict(entry)
    entry.setdefault("installed_at", int(time.time()))
    entry["updated_at"] = int(time.time())
    apps[entry["id"]] = entry
    save(apps)


def delete(app_id: str) -> dict[str, Any] | None:
    apps = load()
    e = apps.pop(app_id, None)
    if e is not None:
        save(apps)
    return e


def listing() -> list[dict[str, Any]]:
    """Shell-facing list: [{id,name,version,type,icon,banner,category,input,...}] sorted by name."""
    from .store import icon_for

    out = []
    for e in load().values():
        if e.get("type") == "flatpak" and (not e.get("icon") or not Path(e["icon"]).is_file()):
            e["icon"] = icon_for(e.get("flatpak_ref") or e["id"]) or None
        out.append({k: e.get(k) for k in (
            "id", "name", "version", "type", "kind", "icon", "banner", "category",
            "description", "input", "update", "installed_at", "updated_at", "path",
            "addon_kind", "customizations", "risk", "warnings", "official", "android_package")})
    return sorted(out, key=lambda e: (e.get("name") or e["id"]).lower())
