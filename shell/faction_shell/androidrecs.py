"""Android's Watch Next and app rows on Home.

/usr/libexec/faction/android-recs (root, while Android runs) copies them from Android's TV provider
to /var/lib/waydroid/faction-recs/<uid>.json for this profile only. Home reads that copy, so a
paused or stopped Android is never woken just to fill Home.

Settings (per profile):
  android.home_rows     False hides all of it (default on)
  android.watch_next    False keeps Watch Next out of Continue Watching (default on)
  android.hidden_rows   keys ("<package>:<row name>") of app rows turned off
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, Property

from . import mock

log = logging.getLogger("faction.shell.androidrecs")

RECS_DIR = Path(os.environ.get("FACTION_ANDROID_RECS_DIR", "/var/lib/waydroid/faction-recs"))
MAX_ROWS = 6          # app rows on Home at once; the rest wait in Settings until others are hidden
MAX_CONTINUE = 30


def read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _cards(items, names: dict[str, str]) -> list[dict]:
    out = []
    for i in items or []:
        if not isinstance(i, dict) or not i.get("id") or not i.get("package"):
            continue
        app = names.get(i["package"], "")
        out.append(dict(i, subtitle=i.get("subtitle") or app,
                        color=mock.color_for(i["package"]),
                        action={"type": "androidrec", "id": i["id"], "package": i["package"],
                                "openable": bool(i.get("openable")), "app": app}))
    return out


def channels(data: dict, names: dict[str, str]) -> list[dict]:
    """Every app row Android has, for Settings: [{key, title, app}]."""
    out = []
    for ch in data.get("channels") or []:
        if isinstance(ch, dict) and ch.get("key"):
            app = names.get(ch.get("package", ""), "") or ch.get("package", "")
            out.append({"key": ch["key"], "title": ch.get("title") or app, "app": app})
    return out


def home_parts(data: dict, names: dict[str, str], values: dict) -> tuple[list, list, list]:
    """(Watch Next cards for Continue Watching, a Watchlist row or nothing, app rows) for Home."""
    if values.get("android.home_rows") is False or not data:
        return [], [], []
    cont = _cards(data.get("watch_next"), names) if values.get("android.watch_next") is not False else []
    watchlist = _cards(data.get("watchlist"), names)
    extra = [{"id": "android.watchlist", "title": "Your watchlist", "style": "wide", "items": watchlist}] \
        if watchlist and values.get("android.watch_next") is not False else []
    hidden = set(values.get("android.hidden_rows") or [])
    rows = []
    for ch in data.get("channels") or []:
        if not isinstance(ch, dict) or ch.get("key") in hidden:
            continue
        items = _cards(ch.get("items"), names)
        if not items:
            continue
        app = names.get(ch.get("package", ""), "")
        title = ch.get("title") or app
        if app and app.casefold() not in title.casefold():
            title = f"{app}: {title}"
        wide = sum(1 for i in items if i.get("wide", True)) * 2 >= len(items)
        rows.append({"id": "android.row:" + ch["key"], "title": title,
                     "style": "wide" if wide else "poster", "items": items})
        if len(rows) >= MAX_ROWS:
            break
    return cont, extra, rows


def merge_continue(jf_cont: list[dict], android: list[dict]) -> list[dict]:
    """One Continue Watching row: Jellyfin's first (its row keeps its id), then Android's."""
    if not android:
        return jf_cont
    if jf_cont:
        first = jf_cont[0]
        rows = [dict(first, items=(first.get("items") or []) + android)] + jf_cont[1:]
        rows[0]["items"] = rows[0]["items"][:MAX_CONTINUE]
        return rows
    return [{"id": "android.continue", "title": "Continue Watching", "style": "wide",
             "items": android[:MAX_CONTINUE]}]


class AndroidRecs(QObject):
    """This profile's copy, reloaded when root replaces it."""
    changed = Signal()

    def __init__(self, enabled: bool = True, path: Path | None = None, parent=None):
        super().__init__(parent)
        self._path = path or RECS_DIR / f"{os.getuid()}.json"
        self._data: dict = {}
        self._watch = None
        if not enabled:
            return
        self._data = read(self._path)
        self._timer = QTimer(self, singleShot=True, interval=500)
        self._timer.timeout.connect(self._reload)
        self._arm()

    def _arm(self):
        """Watch the directory (the copy is replaced by rename). It only exists once Android has
        run with this feature, so look again now and then until it does."""
        from PySide6.QtCore import QFileSystemWatcher
        if self._watch is None:
            self._watch = QFileSystemWatcher(self)
            self._watch.directoryChanged.connect(lambda _d: self._timer.start())
        if self._path.parent.is_dir():
            self._watch.addPath(str(self._path.parent))
            self._reload()
        else:
            QTimer.singleShot(5 * 60 * 1000, self._arm)

    def _reload(self):
        data = read(self._path)
        if data != self._data:
            self._data = data
            self.changed.emit()

    data = Property("QVariantMap", lambda s: s._data, notify=changed)
