"""org.freedesktop.Notifications for the TV session.

Nothing else in the TV session owns this name, so Chromium and Chrome fell back to drawing
their own message-center box in the bottom-right corner, which only lived while the browser
was open and had no way to be dismissed with a remote. With the shell owning the name, every
desktop notification (Chromium, Chrome Flatpak, notify-send, any app) becomes an ordinary
Faction toast: shown for a few seconds, then gone. No actions, no persistence, no history.

Only claimed in the TV session (XDG_CURRENT_DESKTOP=F4CTi0N, set by faction-session-tv). The
name is requested with ALLOW_REPLACEMENT, and the shell is gone in Desktop mode anyway, so
Plasma's or GNOME's own notification server takes it there as usual.
"""
from __future__ import annotations

import html
import logging
import os
import re

log = logging.getLogger("faction.shell.notifications")

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
SHOWN_S = 5.0          # Toasts.qml drops a toast after 5 s
# NotificationClosed reasons (Desktop Notifications spec 1.2)
EXPIRED, DISMISSED, CLOSED_BY_CALL = 1, 2, 3

_BROWSERS = ("chromium", "chrome", "faction browser", "firefox", "brave", "edge")
_TAG = re.compile(r"<[^>]*>")
_SPACE = re.compile(r"[ \t]+")


def wanted(env=None) -> bool:
    """Claim the name only in the TV session (or when forced for testing)."""
    env = os.environ if env is None else env
    force = env.get("FACTION_NOTIFICATIONS", "")
    if force in ("0", "1"):
        return force == "1"
    desktop = env.get("XDG_CURRENT_DESKTOP", "").split(":")[0]
    # gamescope sets XDG_CURRENT_DESKTOP=gamescope for what it runs, the shell included, so the
    # TV session is also known by FACTION_TIER (exported by faction-session-tv). Unserved, the name
    # was left to a D-Bus activation that never comes up: every caller hung 25 s, and Waydroid's
    # client crashed at the end of that wait.
    return desktop == "F4CTi0N" or (desktop == "gamescope" and bool(env.get("FACTION_TIER")))


def clean(text: str) -> str:
    """Plain text from a notification field: no markup, entities decoded, tidy whitespace."""
    text = _TAG.sub("", text or "")
    text = html.unescape(text)
    lines = [_SPACE.sub(" ", ln).strip() for ln in text.replace("\r", "").split("\n")]
    return "\n".join(ln for ln in lines if ln)


def to_toast(app_name: str, summary: str, body: str) -> tuple[str, str, str]:
    """(title, body, icon) for Shell.toast from a Notify call."""
    title, text = clean(summary), clean(body)
    app = clean(app_name)
    if not title:
        title, text = (app or "Notification"), text
    icon = "browser" if any(b in app.lower() for b in _BROWSERS) else "bell"
    return title, text, icon


def make_interface(show, loop):
    """show(title, body, icon) runs on any thread (the caller hops to Qt); loop = the bus loop."""
    from .bus import ServiceInterface, method, dbus_signal

    class Notifications(ServiceInterface):
        def __init__(self):
            super().__init__(NAME)
            self._next = 0
            self._timers = {}

        @method()
        def GetCapabilities(self) -> "as":
            # No "actions"/"persistence": clients keep it a plain, temporary message.
            return ["body"]

        @method()
        def Notify(self, app_name: "s", replaces_id: "u", app_icon: "s", summary: "s", body: "s",
                   actions: "as", hints: "a{sv}", expire_timeout: "i") -> "u":
            if replaces_id:
                nid = replaces_id
            else:
                self._next = self._next % 0xFFFFFFFF + 1
                nid = self._next
            title, text, icon = to_toast(app_name, summary, body)
            log.info("notification from %r: %s", app_name, title)
            show(title, text, icon)
            old = self._timers.pop(nid, None)
            if old:
                old.cancel()
            # tell the sender it's gone when the toast is, so it doesn't keep it as "on screen"
            self._timers[nid] = loop.call_later(SHOWN_S, self._closed, nid, EXPIRED)
            return nid

        @method()
        def CloseNotification(self, id_: "u"):
            # the toast leaves on its own within seconds; just confirm the close
            self._closed(id_, CLOSED_BY_CALL)

        @method()
        def GetServerInformation(self) -> "ssss":
            return ["F4CTi0N", "F4CTi0N", "1", "1.2"]

        def _closed(self, nid, reason):
            t = self._timers.pop(nid, None)
            if t:
                t.cancel()
            self.NotificationClosed(nid, reason)

        @dbus_signal()
        def NotificationClosed(self, id_: "u", reason: "u") -> "uu":
            return [id_, reason]

        @dbus_signal()
        def ActionInvoked(self, id_: "u", action_key: "s") -> "us":
            return [id_, action_key]

    return Notifications()
