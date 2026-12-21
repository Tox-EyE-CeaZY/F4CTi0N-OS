"""Jellyfin integration for F4CTi0N (docs/ARCHITECTURE.md §5).

Shell-facing API (blocking; call from a worker thread):
- home_rows() -> [{id, title, style, items:[{id, title, subtitle, image, banner, progress,
                   action:{type:"jellyfin", item_id, server, browse}}]}]   ([] if not signed in)
- play(item_id, resume=True)     mpv playback with resume + progress sync
- discover()                     LAN servers [{id, name, address}]
- sign_in(address, user, pw) / sign_in_quick_connect(address, on_code)
- signed_in() -> {id, name, address, user_name} | None ;  sign_out()

Lower level: client.JellyfinClient, store, rows, player.
"""
from __future__ import annotations

from .client import AuthError, JellyfinClient, JellyfinError  # noqa: F401
from .discovery import discover  # noqa: F401
from .session import sign_in, sign_in_quick_connect  # noqa: F401
from . import store as _store


def signed_in() -> dict | None:
    srv = _store.active()
    return {k: v for k, v in srv.items() if k != "token"} if srv else None


def home_rows() -> list[dict]:
    from . import rows, session
    c = session.client_for()
    srv = _store.active()
    if not c or not srv:
        return []
    try:
        return rows.home_rows(c, srv["id"], srv.get("name", "Jellyfin"))
    except JellyfinError:
        return []


def search(term: str) -> list[dict]:
    from . import rows, session
    srv = _store.active()
    if not srv:
        return []
    c = session.client_for(srv)
    result = c.items(search=term, types="Movie,Episode,Video,MusicVideo,Audio", limit=50)
    return [rows.card(c, srv["id"], item, wide=True) for item in result.get("Items", [])]


def play(item_id: str, resume: bool = True, wait: bool = True):
    from . import player, session
    c = session.client_for()
    if not c:
        raise AuthError(401, "not signed in to Jellyfin")
    return player.play(c, item_id, resume=resume, wait=wait)


def sign_out() -> None:
    from . import session
    srv = _store.active()
    if not srv:
        return
    c = session.client_for()
    try:
        if c:
            c.logout()
    except JellyfinError:
        pass
    finally:
        _store.forget(srv["id"])
