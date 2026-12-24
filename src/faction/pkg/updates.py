"""Add-on update checks. Each installed app's `update` source is polled:
GitHub Releases (newest non-prerelease, first asset matching the glob) or a
latest.json URL ({version, url, sha256}).

`check(if_due=True)` respects settings `updates.interval_hours`; the user
timer (faction-update.timer) and the faction-pkg service both call it.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from faction.common import settings
from . import installer, manifest as mf, registry, sources, storage, system


def _state_file() -> Path:
    return storage.state_file("updates.json")


def load_state() -> dict[str, Any]:
    try:
        return json.loads(_state_file().read_text())
    except (OSError, ValueError):
        return {"last_check": 0, "available": []}


def _save_state(st: dict) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2))
    os.replace(tmp, f)


def is_due(now: float | None = None) -> bool:
    hours = float(settings.load().get("updates.interval_hours", 6) or 6)
    return (now or time.time()) - load_state().get("last_check", 0) >= hours * 3600


def check(if_due: bool = False, get_json=None) -> list[dict[str, Any]]:
    """Return [{id, name, current, latest, url, sha256, notes}] for apps with a newer release."""
    if if_due and not is_due():
        return load_state().get("available", [])
    available, errors = [], []
    for e in registry.load().values():
        upd = e.get("update")
        if not upd or upd.get("type") not in ("github", "url"):
            continue
        try:
            rel = sources.latest_for(upd, get_json)
        except sources.SourceError as ex:
            errors.append({"id": e["id"], "error": str(ex)})
            continue
        if mf.is_newer(rel.version, e.get("version", "0")):
            available.append({"id": e["id"], "name": e.get("name"), "current": e.get("version"),
                              "latest": rel.version, "url": rel.url, "asset": rel.asset_name,
                              "sha256": rel.sha256, "notes": rel.notes})
    _save_state({"last_check": int(time.time()), "available": available, "errors": errors})
    return available


def apply(items: list[dict[str, Any]] | None = None, progress=None, downloader=None,
          skip_running: bool = True) -> list[dict[str, Any]]:
    """Install the given (or last-checked) updates. Returns per-app outcomes.
    Apps that are open in any profile are skipped and retried next time."""
    items = items if items is not None else load_state().get("available", [])
    results = []
    running = system.running_apps() if skip_running else set()
    for it in items:
        if it["id"] in running:
            results.append({"id": it["id"], "ok": False, "skipped": "app is running"})
            continue
        entry = registry.get(it["id"]) or {}
        try:
            path = (downloader or sources.download)(
                it["url"], Path(tempfile.mkdtemp(dir=sources.downloads_dir())),
                it.get("asset"), it.get("sha256"), progress)
            upd = entry.get("update") or {}
            opts = installer.Opts(
                origin=upd, source=entry.get("source"), version_hint=it["latest"],
                repo=upd.get("repo") if upd.get("type") == "github" else None,
                # an update may not raise the risk the user already accepted
                max_risk=entry.get("risk") or "low")
            try:
                r = installer.install_file(path, progress, opts)
            finally:
                sources.cleanup(path)
            results.append({"id": it["id"], "ok": True, "version": r.version})
        except installer.NeedsConfirmation as ex:
            results.append({"id": it["id"], "ok": False, "needs_review": ex.assessment})
        except (installer.InstallError, sources.SourceError) as ex:
            results.append({"id": it["id"], "ok": False, "error": str(ex)})
    st = load_state()
    done = {r["id"] for r in results if r["ok"]}
    st["available"] = [a for a in st.get("available", []) if a["id"] not in done]
    _save_state(st)
    return results


def update_all(progress=None) -> dict[str, Any]:
    """Update everything the package service owns: system Flatpaks (shared by every profile)
    and add-ons. Runs inside org.faction.Packages (root); the TV session reaches it through the
    UpdateAll job, never by calling this directly (it can't write the system install)."""
    out: dict[str, Any] = {"flatpak": None, "addons": []}
    if system.flatpak_available()[0]:
        if progress:
            progress(5, "Updating Flatpak apps…")
        r = system.runner.run(["flatpak", "update", system.FLATPAK_SCOPE, "-y", "--noninteractive"], timeout=3600)
        out["flatpak"] = r.returncode
        if r.returncode:
            out["flatpak_error"] = (r.stderr or r.stdout or "").strip()[-300:]
    if progress:
        progress(50, "Checking add-ons…")
    out["addons"] = apply(check(), progress)
    return out
