"""Library-backed data (Jellyfin, games) run off the UI thread.

faction.jellyfin: home_rows() -> [{id,title,style,items:[...]}], play(item_id, resume=True, wait=False)
faction.games:    scan() -> [{id,title,subtitle,image,banner,source,kind,action}], launch(game), available()
Both are optional at runtime; missing modules mean empty rows (or mock data in --mock).
"""
from __future__ import annotations

import importlib
import logging
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal, Slot

from . import mock

log = logging.getLogger("faction.shell.providers")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="faction-prov")


def _module(name):
    try:
        return importlib.import_module(name)
    except Exception as e:
        log.info("%s not available: %s", name, e)
        return None


class Providers(QObject):
    _done = Signal(object, object, str)

    def __init__(self, use_mock: bool, parent=None):
        super().__init__(parent)
        self.use_mock = use_mock
        self._done.connect(self._finish)

    def run(self, fn, cb):
        fut = _pool.submit(fn)
        fut.add_done_callback(lambda f: self._done.emit(cb, f.result() if not f.exception() else None,
                                                        str(f.exception() or "")))

    @Slot(object, object, str)
    def _finish(self, cb, result, err):
        if err:
            log.warning("provider error: %s", err)
        cb(result)

    # --- jellyfin ---
    def jellyfin_rows(self, cb):
        def work():
            jf = _module("faction.jellyfin")
            if jf is not None and hasattr(jf, "home_rows"):
                rows = jf.home_rows() or []
                if rows or not self.use_mock:
                    return rows
            return mock.jellyfin_rows() if self.use_mock else []
        self.run(work, cb)

    def jellyfin_play(self, item_id):
        def work():
            jf = _module("faction.jellyfin")
            if jf is not None and hasattr(jf, "play"):
                return jf.play(item_id, resume=True, wait=False)
            return None
        self.run(work, lambda _r: None)

    # --- games ---
    def games(self, cb, refresh_art=False):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "scan"):
                if hasattr(g, "available") and not g.available():
                    return []
                res = g.scan() or []
                if res or not self.use_mock:
                    return res
            return mock.games() if self.use_mock else []
        self.run(work, cb)
        if refresh_art:
            def art():
                g = _module("faction.games")
                if g is not None and hasattr(g, "refresh_art"):
                    g.refresh_art()
                    return True
                return False
            self.run(art, lambda changed: changed and self.games(cb))

    def tag_shell(self, wid: int):
        """Let gamescope find/focus the shell window (faction.games.tag_shell)."""
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "tag_shell"):
                g.tag_shell(hex(wid))
        self.run(work, lambda _r: None)

    def game_overlay(self, cb):
        """Home while something runs under gamescope. The shell is behind it, so bring the shell
        to the front first, or the overlay is drawn where nobody can see it. An app (the browser,
        web apps) just goes back to F4CTi0N and keeps running: [] (its tile resumes it). A game
        returns overlay_actions() for "Back to Faction" / "Quit"; nothing running: []."""
        def work():
            g = _module("faction.games")
            if g is None or not hasattr(g, "running"):
                return []
            entry = g.running()
            if entry is None:
                return []
            if hasattr(g, "back_to_home"):
                g.back_to_home()
            if entry.get("kind") == "app":
                return []
            return g.overlay_actions()
        self.run(work, lambda acts: cb(acts or []))

    def game_action(self, action_id):
        def work():
            g = _module("faction.games")
            if g is None:
                return
            fn = {"home": "back_to_home", "quit": "quit_game", "resume": "resume"}.get(action_id)
            if fn and hasattr(g, fn):
                getattr(g, fn)()
        self.run(work, lambda _r: None)

    def game_launch(self, game):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "launch"):
                return g.launch(game)
            return None
        self.run(work, lambda _r: None)


    # --- mode switcher (F4CTi0N / Steam / Desktop) ---
    STEAM_ENTRY = {"id": "steam:bigpicture", "title": "Steam", "kind": "game", "source": "custom"}

    def steam_status(self, cb):
        """cb({"ok": bool, "reason": str, "running": bool}). Steam needs the full tier and an install."""
        def work():
            g = _module("faction.games")
            if self.use_mock and g is None:
                return {"ok": True, "reason": "", "running": False}
            if g is None:
                return {"ok": False, "reason": "Games support isn't installed", "running": False}
            if hasattr(g, "available") and not g.available():
                return {"ok": False, "reason": "Steam needs the full tier (a Vulkan GPU)", "running": False}
            st = _module("faction.games.steam")
            installed = bool(st.is_installed()) if st is not None and hasattr(st, "is_installed") else False
            if not installed and not self.use_mock:
                return {"ok": False, "reason": "Steam isn't installed", "running": False}
            r = g.running() if hasattr(g, "running") else None
            return {"ok": True, "reason": "", "running": bool(r and r.get("id") == self.STEAM_ENTRY["id"]),
                    "game": bool(r)}
        self.run(work, lambda r: cb(r or {"ok": False, "reason": "Steam isn't available", "running": False}))

    def steam_bigpicture(self, cb):
        """Big Picture via faction.games.launch(): wrapped in gamescope unless we already are in it,
        and tracked so Guide offers Back to Faction. cb(error_or_None)."""
        def work():
            g = _module("faction.games")
            if g is None:
                return "Games support isn't installed"
            flat = False
            st = _module("faction.games.steam")
            try:
                flat = bool(st and any(st.is_flatpak_root(r) for r in st.steam_roots()))
            except Exception:
                flat = False
            base = ["flatpak", "run", "com.valvesoftware.Steam"] if flat else ["steam"]
            entry = dict(self.STEAM_ENTRY, exec=base + ["-gamepadui"])
            try:
                g.launch(entry)
            except Exception as e:
                return str(e)
            return None
        self.run(work, lambda e: cb(e if isinstance(e, str) else None))

    def focus_shell(self, cb=lambda _r: None):
        """Raise the shell above a running game/Steam (game keeps running)."""
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "running") and g.running() is not None:
                g.back_to_home()
                return True
            return False
        self.run(work, cb)

    def resume_game(self):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "running") and g.running() is not None:
                g.resume()
        self.run(work, lambda _r: None)
