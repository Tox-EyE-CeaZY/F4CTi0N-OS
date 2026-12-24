"""Which installed apps have an update waiting, and updating one app on its own.

Used by the Store's Updates tab, the update glyph on app tiles and the tile's hold-OK menu.
Covers what the package service owns: system Flatpaks (shared by every profile) and Faction
add-ons. Steam games are read in the shell from Steam's own files (faction.games.steam).

The list is cached in pending.json so the shell can show badges at once, without a network call:
  {"checked": unix time, "apps": [{id, name, kind: flatpak|addon, current, latest, icon}]}
Automatic updates (faction-update-apps.timer) still run; this only shows what is waiting
between runs, what failed and what was skipped because the app was open.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

from . import manifest as mf, registry, sources, system, updates

log = logging.getLogger(__name__)
APP_ID_RE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_-]+){2,}$")


def _file():
    from . import storage
    return storage.state_file("pending.json")


def load() -> dict[str, Any]:
    try:
        d = json.loads(_file().read_text())
        if isinstance(d, dict) and isinstance(d.get("apps"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"checked": 0, "apps": []}


def _save(apps: list[dict[str, Any]], checked: int | None = None) -> dict[str, Any]:
    st = {"checked": int(checked if checked is not None else load().get("checked", 0)),
          "apps": sorted(apps, key=lambda a: (a.get("name") or a["id"]).lower())}
    f = _file()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2))
    os.chmod(tmp, 0o644)  # every profile's shell reads it
    os.replace(tmp, f)
    return st


def _icon(app_id: str) -> str:
    try:
        from . import store
        return store.icon_for(app_id)
    except Exception:  # noqa: BLE001 - an icon is never worth failing a check
        return ""


def _flatpak_updates(app_id: str = "") -> dict[str, str] | None:
    """{app id: new version} for system Flatpak apps with an update on their remote.
    None when Flatpak isn't there or the remotes couldn't be reached."""
    if not system.flatpak_available()[0]:
        return None
    r = system.runner.run(["flatpak", "remote-ls", system.FLATPAK_SCOPE, "--updates", "--app",
                           "--columns=application,version"], timeout=180)
    if r.returncode:
        log.warning("flatpak remote-ls --updates failed: %s", (r.stderr or r.stdout or "").strip()[-300:])
        return None
    out = {}
    for line in r.stdout.splitlines():
        cols = line.split("\t")
        aid = cols[0].strip()
        if APP_ID_RE.fullmatch(aid) and (not app_id or aid == app_id):
            out[aid] = cols[1].strip() if len(cols) > 1 else ""
    return out


def _flatpak_entry(aid: str, latest: str, reg: dict) -> dict[str, Any]:
    e = reg.get(aid) or {}
    return {"id": aid, "name": e.get("name") or aid.rsplit(".", 1)[-1], "kind": "flatpak",
            "current": "", "latest": latest, "icon": e.get("icon") or _icon(aid)}


def _addon_entry(e: dict, rel) -> dict[str, Any]:
    return {"id": e["id"], "name": e.get("name") or e["id"], "kind": "addon", "current": e.get("version", ""),
            "latest": rel.version, "icon": e.get("icon") or "", "url": rel.url, "asset": rel.asset_name,
            "sha256": rel.sha256, "notes": rel.notes}


def check_all(get_json=None) -> dict[str, Any]:
    """Ask every source. A source that can't be reached keeps what it said last time."""
    reg = registry.load()
    old = {a["id"]: a for a in load()["apps"]}
    apps: list[dict[str, Any]] = []
    fp = _flatpak_updates()
    if fp is None:
        apps += [a for a in old.values() if a.get("kind") == "flatpak"]
    else:
        apps += [_flatpak_entry(aid, ver, reg) for aid, ver in fp.items()]
    for e in reg.values():
        upd = e.get("update") or {}
        if upd.get("type") not in ("github", "url"):
            continue
        try:
            rel = sources.latest_for(upd, get_json)
        except sources.SourceError:
            if e["id"] in old:
                apps.append(old[e["id"]])
            continue
        if mf.is_newer(rel.version, e.get("version", "0")):
            apps.append(_addon_entry(e, rel))
    return _save(apps, int(time.time()))


def check_one(app_id: str, get_json=None) -> dict[str, Any]:
    """Check one app. Returns {"id", "update": bool, "latest"?, "error"?, "pending": state}."""
    reg = registry.load()
    e = reg.get(app_id)
    flatpak = (e or {}).get("type") == "flatpak" or (not e and app_id in system.flatpak_apps())
    others = [a for a in load()["apps"] if a["id"] != app_id]
    found: dict[str, Any] | None = None
    if flatpak:
        fp = _flatpak_updates(app_id)
        if fp is None:
            return {"id": app_id, "update": False, "error": "Couldn't reach the app's repository", "pending": load()}
        if app_id in fp:
            found = _flatpak_entry(app_id, fp[app_id], reg)
    elif e and (e.get("update") or {}).get("type") in ("github", "url"):
        try:
            rel = sources.latest_for(e["update"], get_json)
        except sources.SourceError as ex:
            return {"id": app_id, "update": False, "error": str(ex), "pending": load()}
        if mf.is_newer(rel.version, e.get("version", "0")):
            found = _addon_entry(e, rel)
    elif e:
        return {"id": app_id, "update": False, "error": "This app doesn't say where its updates come from",
                "pending": load()}
    else:
        return {"id": app_id, "update": False, "error": "This app isn't installed", "pending": load()}
    st = _save(others + ([found] if found else []))
    return {"id": app_id, "update": bool(found), "latest": (found or {}).get("latest", ""), "pending": st}


def update_one(app_id: str, progress=None) -> dict[str, Any]:
    """Update one app now (the person asked for it). Returns {"id", "ok", "error"?, "pending"}."""
    progress = progress or (lambda p, m: None)
    item = next((a for a in load()["apps"] if a["id"] == app_id), None)
    if item is None:
        res = check_one(app_id)
        item = next((a for a in res["pending"]["apps"] if a["id"] == app_id), None)
        if item is None:
            return {"id": app_id, "ok": True, "uptodate": True, "pending": res["pending"]}
    if item["kind"] == "flatpak":
        progress(5, "Updating…")
        r = system.runner.run(["flatpak", "update", system.FLATPAK_SCOPE, "-y", "--noninteractive", app_id],
                              timeout=3600)
        ok, err = r.returncode == 0, (r.stderr or r.stdout or "").strip()[-300:]
    else:
        res = updates.apply([item], progress)
        r0 = res[0] if res else {"ok": False, "error": "nothing to install"}
        ok = bool(r0.get("ok"))
        err = ("Close the app first, then try again" if r0.get("skipped")
               else "This update needs a review: install it from the Store" if r0.get("needs_review")
               else r0.get("error", ""))
    progress(95, "Checking…")
    st = load()
    if ok:
        st = _save([a for a in st["apps"] if a["id"] != app_id])
    return {"id": app_id, "ok": ok, **({} if ok else {"error": err or "The update failed"}), "pending": st}


def forget_updated() -> dict[str, Any]:
    """After an automatic update run: drop entries that are now current (installed version moved
    on, or the app is gone). Flatpak entries are re-checked by the next check_all()."""
    reg = registry.load()
    keep = []
    for a in load()["apps"]:
        if a["kind"] == "addon":
            e = reg.get(a["id"])
            if not e or not mf.is_newer(a.get("latest", "0"), e.get("version", "0")):
                continue
        keep.append(a)
    return _save(keep)
