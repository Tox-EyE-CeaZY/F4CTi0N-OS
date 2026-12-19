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
        """If a game is running, focus the shell and return overlay_actions(); else []."""
        def work():
            g = _module("faction.games")
            if g is None or not hasattr(g, "running") or g.running() is None:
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
