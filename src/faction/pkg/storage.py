"""Where faction.pkg keeps its own files.

Installs are device-wide (docs/USERS.md §2): app files in /var/lib/faction/apps/<id>,
registry /var/lib/faction/apps.json, written by the system service (user `faction`).
Per-profile app data: ~/.local/share/faction/appdata/<id> (paths.APP_DATA).
"""
from __future__ import annotations

import os
from pathlib import Path

from faction.common import paths


def shared_writable() -> bool:
    """True when this process may write the shared install location (system service, root, tests)."""
    d = paths.APPS_DIR
    probe = d if d.exists() else d.parent
    return probe.exists() and os.access(probe, os.W_OK)


def _base() -> Path:
    return paths.STATE / "pkg" if shared_writable() else paths.DATA / "pkg"


def cache_dir() -> Path:
    d = _base() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def state_file(name: str) -> Path:
    b = _base()
    b.mkdir(parents=True, exist_ok=True)
    return b / name


def incoming_dir() -> Path:
    """Drop folder (2770 faction:faction, via tmpfiles.d) where a profile copies a local file
    so the system service can read it (profile homes are 0700)."""
    return paths.STATE / "incoming"


def app_data_dir(app_id: str) -> Path:
    d = paths.APP_DATA / app_id
    d.mkdir(parents=True, exist_ok=True)
    return d
