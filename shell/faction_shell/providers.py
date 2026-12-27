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
_overlay_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="faction-overlay")   # show/hide stay in order
# Opening/switching apps never waits behind slow network work (Jellyfin, Pluto guide, cover art)
# on _pool: a press goes straight to its own worker, in order.
_launch_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="faction-launch")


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

    def run(self, fn, cb, pool=None):
        fut = (pool or _pool).submit(fn)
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

    def jellyfin_search(self, term, cb):
        def work():
            if self.use_mock:
                return [i for row in mock.jellyfin_rows() for i in row["items"]
                        if term.casefold() in i["title"].casefold()]
            jf = _module("faction.jellyfin")
            return jf.search(term) if jf else []
        self.run(work, cb)

    def jellyfin_play(self, item_id):
        def work():
            jf = _module("faction.jellyfin")
            if jf is not None and hasattr(jf, "play"):
                return jf.play(item_id, resume=True, wait=False)
            return None
        self.run(work, lambda _r: None)

    # --- live TV (Pluto) ---
    def livetv_guide(self, cb, force=False):
        def work():
            if self.use_mock:
                return mock.livetv_guide()
            lt = _module("faction.livetv")
            if lt is None:
                return {"channels": [], "categories": [], "error": "Live TV isn't installed"}
            return lt.guide(force=force)
        self.run(work, lambda r: cb(r or {"channels": [], "categories": [], "error": "Couldn't load the guide"}))

    def livetv_rows(self, cb):
        def work():
            if self.use_mock:
                return mock.livetv_rows()
            lt = _module("faction.livetv")
            return lt.home_rows() if lt is not None else []
        self.run(work, cb)

    def livetv_argv(self, channel_id, channel_ids, cb):
        """cb(argv) for mpv on that channel, or cb(error str)."""
        def work():
            lt = _module("faction.livetv")
            if lt is None:
                return "Live TV isn't installed"
            try:
                return lt.player_argv(channel_id, channel_ids)
            except Exception as e:      # PlutoError, OSError: shown to the person as a toast
                return str(e) or "Pluto TV didn't answer"
        self.run(work, lambda r: cb(r if r is not None else "Pluto TV didn't answer"))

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

    def game_overlay(self, cb, over_ok=False):
        """Home while something runs under gamescope -> cb(actions, over_app).
        An app (the browser, web apps) just goes back to F4CTi0N and keeps running: [] (its tile
        resumes it). A game returns overlay_actions() for "Back to Faction" / "Quit": drawn over the
        game when it is showing and over_ok (the shell has an overlay window), otherwise the shell is
        brought to the front first so the sidebar isn't drawn where nobody can see it. Nothing: []."""
        def work():
            g = _module("faction.games")
            if g is None or not hasattr(g, "running"):
                return [], False
            entry = g.running()
            if entry is None:
                return [], False
            front = bool(hasattr(g, "in_front") and g.in_front())
            # Steam Big Picture behaves like an app here: its own overlay competes with ours for the
            # keys, so Home goes straight back to Faction (quit it from recents or Steam's menu).
            plain = entry.get("kind") == "app" or entry.get("id") == self.STEAM_ENTRY["id"]
            if plain or not (over_ok and front):
                if hasattr(g, "back_to_home"):
                    g.back_to_home()
            if plain:
                return [], False
            return g.overlay_actions(), bool(over_ok and front)
        self.run(work, lambda r: cb(*(r or ([], False))))

    def app_in_front(self, cb):
        """cb(True) while an app/game is showing under gamescope: menus open over it."""
        def work():
            g = _module("faction.games")
            return bool(g is not None and hasattr(g, "in_front") and g.in_front())
        self.run(work, lambda r: cb(bool(r)))

    def front_app_id(self, cb):
        """cb(id) of the app showing under gamescope (e.g. "builtin:browser"), None for the shell."""
        def work():
            g = _module("faction.games")
            return g.front_id() if g is not None and hasattr(g, "front_id") else None
        self.run(work, lambda r: cb(r))

    def tag_overlay(self, wid: int):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "tag_overlay"):
                g.tag_overlay(hex(wid))
        _overlay_pool.submit(work)

    def show_overlay(self, wid: int, shown: bool, focus: bool | None = None):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "show_overlay"):
                if focus is None:
                    g.show_overlay(hex(wid), shown)
                else:
                    g.show_overlay(hex(wid), shown, focus)
        _overlay_pool.submit(work)

    def game_action(self, action_id):
        def work():
            g = _module("faction.games")
            if g is None:
                return
            fn = {"home": "back_to_home", "quit": "quit_game", "resume": "resume"}.get(action_id)
            if fn and hasattr(g, fn):
                getattr(g, fn)()
        self.run(work, lambda _r: None)

    def android_thaw(self, hold_s, cb):
        """Wake a paused Android behind Faction (not shown), then cb(ok)."""
        def work():
            g = _module("faction.games")
            if g is None or not hasattr(g, "thaw_android"):
                return False
            g.thaw_android(hold_s)
            return True
        self.run(work, lambda r: cb(bool(r)), pool=_launch_pool)

    def game_launch(self, game):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "launch"):
                return g.launch(game)
            return None
        self.run(work, lambda _r: None, pool=_launch_pool)


    # --- mode switcher (F4CTi0N / Steam / Desktop) ---
    STEAM_ENTRY = {"id": "steam:bigpicture", "title": "Steam", "kind": "game", "source": "custom", "icon": "gamepad"}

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
            open_ = g.running_apps() if hasattr(g, "running_apps") else []
            steam_up = any(a.get("id") == self.STEAM_ENTRY["id"] for a in open_)
            return {"ok": True, "reason": "", "running": steam_up,
                    "game": any(a.get("id") != self.STEAM_ENTRY["id"] and a.get("kind", "game") == "game" for a in open_)}
        self.run(work, lambda r: cb(r or {"ok": False, "reason": "Steam isn't available", "running": False}))

    def steam_bigpicture(self, cb, url=""):
        """Big Picture via faction.games.launch(): wrapped in gamescope unless we already are in it,
        and tracked so Guide offers Back to Faction. url (steam://open/downloads) opens that page;
        an already open Steam just shows it. cb(error_or_None)."""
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
            page = url if url.startswith("steam://") else ""
            if not page:
                ing = _module("faction.games.ingame")
                # Already running without Big Picture (preloaded with -silent, or left by a game): a
                # second `steam -gamepadui` only hands its arguments over, so ask for Big Picture by URL.
                if ing is not None and ing.steam_client_pids(ing._proc_cmdlines()):
                    page = "steam://open/bigpicture"
            entry = dict(self.STEAM_ENTRY, exec=base + ["-gamepadui"] + ([page] if page else []))
            try:
                g.launch(entry)
            except Exception as e:
                return str(e)
            return None
        self.run(work, lambda e: cb(e if isinstance(e, str) else None))

    def preload_tick(self, since_home_s, cb=lambda _r: None):
        """Steam/Android in the background (src/faction/preload.py). cb({"steam": ..., "android": ...})."""
        def work():
            pre = _module("faction.preload")
            return pre.tick(since_home_s) if pre is not None else {}
        self.run(work, lambda r: cb(r or {}))

    def hidden_apps(self) -> list[str]:
        """Cheap, for the UI thread: preloaded apps not opened yet (no liveness check, no lock)."""
        g = _module("faction.games.ingame")
        s = getattr(g, "_session", None) if g is not None else None
        return [i for i, a in list(getattr(s, "apps", {}).items()) if getattr(a, "hidden", False)]

    def focus_shell(self, cb=lambda _r: None):
        """Raise the shell above a running game/Steam (game keeps running). cb(True) if an app was
        showing and is now behind the shell (so it should be resumed afterwards)."""
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "running") and g.running() is not None:
                front = g.in_front() if hasattr(g, "in_front") else True
                g.back_to_home()
                return front
            return False
        self.run(work, cb, pool=_launch_pool)

    def front_known(self) -> bool:
        """Cheap, for the UI thread: the game session shows an app (no liveness check, no lock)."""
        g = _module("faction.games.ingame")
        s = getattr(g, "_session", None) if g is not None else None
        return bool(s is not None and getattr(s, "front", None) is not None)

    # --- recents (double-tap Home): what is open, switch to it, quit it ---
    def tracked(self, key: str) -> bool:
        """Cheap, for the UI thread: an app with this launch key is open (no liveness check)."""
        g = _module("faction.games.ingame")
        s = getattr(g, "_session", None) if g is not None else None
        return bool(s is not None and key in getattr(s, "apps", {}))

    def running_apps(self, cb):
        def work():
            g = _module("faction.games")
            res = g.running_apps() if g is not None and hasattr(g, "running_apps") else []
            return res or (mock.running_apps() if self.use_mock else [])
        self.run(work, lambda r: cb(r or []))

    def switch_app(self, app_id, cb=lambda _r: None):
        def work():
            g = _module("faction.games")
            return bool(g is not None and hasattr(g, "resume") and g.resume(app_id))
        self.run(work, cb, pool=_launch_pool)

    def quit_app(self, app_id, cb=lambda _r: None):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "quit_game"):
                g.quit_game(app_id)
            return True
        self.run(work, cb)

    def cancel_launch(self, key: str):
        """Stop an app that is still starting. Same queue as game_launch, so it runs after it."""
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "quit_game"):
                g.quit_game(key)
        self.run(work, lambda _r: None, pool=_launch_pool)

    def kodi_playing(self, cb):
        """cb([player ids]) Kodi is playing (JSON-RPC on localhost; [] if no Kodi)."""
        from . import kodi
        self.run(kodi.playing, lambda r: cb(r or []))

    def kodi_set_paused(self, ids, paused):
        from . import kodi
        self.run(lambda: kodi.set_paused(list(ids or []), paused), lambda _r: None)

    def game_in_front(self, cb):
        """cb(True) while a game (not an app such as YouTube or the browser) is on screen."""
        def work():
            g = _module("faction.games")
            if g is None or not hasattr(g, "running"):
                return False
            e = g.running()
            front = g.in_front() if hasattr(g, "in_front") else True
            return bool(e and e.get("kind", "game") == "game" and front)
        self.run(work, lambda r: cb(bool(r)))

    def resume_game(self):
        def work():
            g = _module("faction.games")
            if g is not None and hasattr(g, "running") and g.running() is not None:
                g.resume()
        self.run(work, lambda _r: None, pool=_launch_pool)
