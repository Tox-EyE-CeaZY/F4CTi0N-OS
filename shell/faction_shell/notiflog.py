"""History of notifications (the list behind the bell).

Every toast the shell shows is also kept here, so a notification that went by in five seconds can
be read later. Stored per profile: each profile is its own Linux user, so the file lives in that
user's state directory and nobody sees another profile's list.

Repeats are grouped: the same title and body is one row with a count (update notices group by
title alone, so a pile of "Update available" for different apps is one row). The list is capped.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot

log = logging.getLogger("faction.shell.notiflog")

MAX_ITEMS = 100
# progress chatter that isn't worth keeping ("Checking for updates…")
_SKIP_ICONS = ("refresh",)


def default_path() -> Path:
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return state / "faction" / "notifications.json"


def group_key(title: str, body: str, icon: str) -> str:
    if icon in ("update", "download") and "update" in title.lower():
        return "t:" + title
    return "tb:" + title + "\n" + body


def ago(ts: float, now: float | None = None) -> str:
    s = max(0, int((time.time() if now is None else now) - ts))
    if s < 60:
        return "Just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        h = s // 3600
        return f"{h} hour{'s' if h != 1 else ''} ago"
    d = s // 86400
    return "Yesterday" if d == 1 else f"{d} days ago"


class NotificationLog(QObject):
    itemsChanged = Signal()

    def __init__(self, path: Path | None = None, parent=None):
        super().__init__(parent)
        self._path = path
        self._rows: list[dict] = []     # newest first
        self._next = 1
        self._load()

    # ---- state ----
    def _load(self):
        try:
            data = json.loads(self._path.read_text()) if self._path and self._path.exists() else []
        except (OSError, ValueError):
            data = []
        self._rows = [r for r in data if isinstance(r, dict) and "title" in r and "ts" in r][:MAX_ITEMS]
        for r in self._rows:
            r.setdefault("id", 0)
        self._next = max([r["id"] for r in self._rows] + [0]) + 1

    def _save(self):
        if not self._path:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._rows))
            tmp.replace(self._path)
        except OSError as e:
            log.warning("couldn't save notifications: %s", e)

    def _changed(self):
        self._save()
        self.itemsChanged.emit()

    # ---- adding ----
    @Slot(str, str, str)
    def add(self, title, body, icon):
        icon = icon or "info"
        if icon in _SKIP_ICONS or not (title or body):
            return
        key = group_key(title, body, icon)
        now = time.time()
        row = next((r for r in self._rows if r.get("key") == key), None)
        if row:
            self._rows.remove(row)
            row.update(count=row.get("count", 1) + 1, ts=now, read=False, body=body, icon=icon)
        else:
            row = {"id": self._next, "key": key, "title": title, "body": body, "icon": icon,
                   "ts": now, "count": 1, "read": False}
            self._next += 1
        self._rows.insert(0, row)
        del self._rows[MAX_ITEMS:]
        self._changed()

    # ---- reading ----
    def _get_items(self):
        now = time.time()
        return [{"id": r["id"], "title": r["title"], "body": r.get("body", ""), "icon": r.get("icon", "info"),
                 "count": r.get("count", 1), "read": r.get("read", False), "when": ago(r["ts"], now)}
                for r in self._rows]

    def _get_unread(self):
        return sum(1 for r in self._rows if not r.get("read"))

    items = Property("QVariantList", _get_items, notify=itemsChanged)
    unread = Property(int, _get_unread, notify=itemsChanged)

    # ---- changing ----
    @Slot()
    def refresh(self):
        """Re-read the times ("5 min ago") when the list opens."""
        self.itemsChanged.emit()

    @Slot()
    def markAllRead(self):
        if any(not r.get("read") for r in self._rows):
            for r in self._rows:
                r["read"] = True
            self._changed()

    @Slot(int)
    def dismiss(self, nid):
        n = len(self._rows)
        self._rows = [r for r in self._rows if r["id"] != nid]
        if len(self._rows) != n:
            self._changed()

    @Slot()
    def clearAll(self):
        if self._rows:
            self._rows = []
            self._changed()
