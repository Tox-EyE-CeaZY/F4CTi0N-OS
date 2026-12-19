"""Customizations at runtime (per profile). Used by the shell and session, not by the installer.

- active(type)       enabled customizations of this profile (empty in Safe Mode)
- enable/disable     per profile, ~/.config/faction/customizations.json
- Safe Mode          customizations off: kernel arg `faction.safe=1`, flag file, Back held at boot
                     (session writes the flag), or automatically after 3 shell crashes in a row
- fire(event, data)  run hook customizations for an event (non-blocking, 10 s timeout each)
- provider_rows()    content rows from provider customizations (for Home / search)
- start_services()   start service customizations (niced) for this session
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from faction.common import paths
from . import manifest as mf, registry

CRASH_LIMIT = 3
HOOK_TIMEOUT = 10
PROVIDER_TIMEOUT = 8


# ---- per-profile state -----------------------------------------------------

def _state_file() -> Path:
    return paths.CONFIG / "customizations.json"


def _load() -> dict:
    try:
        return json.loads(_state_file().read_text())
    except (OSError, ValueError):
        return {"disabled": [], "crashes": 0}


def _save(st: dict) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=2))
    tmp.replace(f)


def set_enabled(addon_id: str, enabled: bool) -> None:
    st = _load()
    dis = set(st.get("disabled", []))
    (dis.discard if enabled else dis.add)(addon_id)
    st["disabled"] = sorted(dis)
    _save(st)


# ---- safe mode ---------------------------------------------------------------

def _safe_flag() -> Path:
    return paths.RUNTIME / "safe-mode"


def safe_mode() -> bool:
    if _safe_flag().exists():
        return True
    try:
        if "faction.safe=1" in Path("/proc/cmdline").read_text().split():
            return True
    except OSError:
        pass
    return _load().get("crashes", 0) >= CRASH_LIMIT


def enter_safe_mode() -> None:
    _safe_flag().parent.mkdir(parents=True, exist_ok=True)
    _safe_flag().touch()


def leave_safe_mode() -> None:
    _safe_flag().unlink(missing_ok=True)
    st = _load()
    st["crashes"] = 0
    _save(st)


def shell_started() -> None:
    """Session calls this each time it (re)starts the shell."""
    st = _load()
    st["crashes"] = st.get("crashes", 0) + 1
    _save(st)


def shell_healthy() -> None:
    """Shell calls this once Home has been up ~30 s: resets the crash counter."""
    st = _load()
    if st.get("crashes"):
        st["crashes"] = 0
        _save(st)


# ---- queries -------------------------------------------------------------------

def installed() -> list[dict[str, Any]]:
    """All customizations with their enabled state (for Settings → Customizations)."""
    dis = set(_load().get("disabled", []))
    out = []
    for e in registry.load().values():
        for c in e.get("customizations") or []:
            out.append(dict(c, addon=e["id"], addon_name=e.get("name"), risk=e.get("risk"),
                            enabled=e["id"] not in dis))
    return out


def active(ctype: str | None = None) -> list[dict[str, Any]]:
    if safe_mode():
        return []
    return [c for c in installed() if c["enabled"] and (ctype is None or c["type"] == ctype)]


def theme() -> dict[str, Any] | None:
    """Last enabled theme's theme.json merged with its folder path (shell applies it)."""
    for c in reversed(active("theme")):
        p = Path(c["path"])
        f = p / "theme.json" if p.is_dir() else p
        try:
            data = json.loads(f.read_text())
            return dict(data, base=str(f.parent), addon=c["addon"])
        except (OSError, ValueError):
            continue
    return None


def shell_plugins(slot: str | None = None) -> list[dict[str, Any]]:
    return [c for c in active("shell-plugin") if slot is None or c.get("slot") == slot]


# ---- hooks / providers / services -------------------------------------------------

def _env(c: dict) -> dict[str, str]:
    env = dict(os.environ)
    env.update(FACTION_APP_ID=c["addon"], FACTION_APP_DATA=str(paths.APP_DATA / c["addon"]),
               FACTION_REMOTE_API="ws://127.0.0.1:7381/api")
    (paths.APP_DATA / c["addon"]).mkdir(parents=True, exist_ok=True)
    return env


def fire(event: str, data: dict | None = None, wait: bool = False) -> list[threading.Thread]:
    """Run every hook subscribed to `event`. Payload is JSON on stdin: {"event", "data", "time"}."""
    if event not in mf.HOOK_EVENTS:
        raise ValueError(f"unknown event {event}")
    payload = json.dumps({"event": event, "data": data or {}, "time": int(time.time())})
    threads = []
    for c in active("hook"):
        if event not in c.get("events", []):
            continue

        def run(c=c):
            try:
                subprocess.run([c["path"], event], input=payload, text=True, env=_env(c),
                               cwd=str(Path(c["path"]).parent), timeout=HOOK_TIMEOUT,
                               capture_output=True)
            except (OSError, subprocess.SubprocessError):
                pass

        t = threading.Thread(target=run, daemon=True)
        t.start()
        threads.append(t)
    if wait:
        for t in threads:
            t.join()
    return threads


def provider_rows(query: str | None = None) -> list[dict[str, Any]]:
    """Ask each provider for rows: `<entry> rows` or `<entry> search <query>`, JSON on stdout:
    {"rows":[{"title": str, "items":[{"title","subtitle"?,"image"?,"action":{...}}]}]}
    action: {"type":"url","url"} | {"type":"app","id","args"?} | {"type":"media","url"}."""
    rows = []
    for c in active("provider"):
        args = [c["path"], "search", query] if query else [c["path"], "rows"]
        try:
            r = subprocess.run(args, env=_env(c), cwd=str(Path(c["path"]).parent),
                               capture_output=True, text=True, timeout=PROVIDER_TIMEOUT)
            data = json.loads(r.stdout or "{}")
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        for row in data.get("rows", [])[:10]:
            if isinstance(row, dict) and isinstance(row.get("items"), list):
                rows.append({"title": str(row.get("title", c.get("name", c["addon"]))),
                             "items": [i for i in row["items"][:50] if isinstance(i, dict)],
                             "addon": c["addon"]})
    return rows


def start_services() -> list[subprocess.Popen]:
    """Start service customizations for this TV session (nice 10). They stop with the session."""
    procs = []
    for c in active("service"):
        try:
            procs.append(subprocess.Popen(["nice", "-n", "10", c["path"]], env=_env(c),
                                          cwd=str(Path(c["path"]).parent),
                                          stdin=subprocess.DEVNULL))
        except OSError:
            pass
    return procs
