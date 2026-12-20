"""Games & launchable apps for F4CTi0N (docs/ARCHITECTURE.md §5).

Shell-facing API (blocking; call from a worker thread):
- scan() -> [{id, title, subtitle, image, banner, source: steam|heroic|lutris|desktop|flatpak|custom,
              kind: game|app, last_played, action:{type:"game", id}, ...}]
- launch(entry_or_id) -> Popen       (LaunchError on lite tier for kind=game, or missing launcher)
- available() -> bool                 games usable on this device (full tier)
- candidates()                        every installed app not yet in the library (Add-to-Games picker)
- add_custom(title, exec) / add_custom(entry=candidate) ; remove_custom(id) ; hide(id, True|False)
- refresh_art()                       download missing covers/icons (background worker), then scan() again
Every entry always has image (cover 600x900), banner (16:9), icon: real art or a generated SVG.

In-game (gamescope, full tier): running() -> entry|None ; overlay_actions() -> [{id:"home",
label:"Back to Faction"}, {id:"quit", ...}] ; back_to_home() ; resume() ; quit_game() ;
tag_shell(x_window_id) once at shell start. Menus over the app: tag_overlay(x_window_id) once,
show_overlay(x_window_id, shown, focus=shown), in_front() -> True while an app is showing on top of the shell.
"""
from __future__ import annotations

from .launcher import LaunchError, tier  # noqa: F401
from .library import add_custom, candidates, hide, refresh_art, remove_custom, scan  # noqa: F401
from . import launcher as _launcher, library as _library, ingame as _running


def available() -> bool:
    return tier() == "full"


def launch(entry: dict | str):
    g = _library.find(entry) if isinstance(entry, str) else entry
    if not g:
        raise LaunchError(f"unknown entry {entry!r}")
    s = _running.session()
    if s.running() and s.entry["id"] == g["id"]:
        s.resume()
        return s.proc
    if s.running():
        s.quit()
    proc = _launcher.launch(g)
    _library.mark_played(g["id"])
    s.started(g, proc)
    return proc


def running():
    return _running.session().running()


def overlay_actions():
    return _running.session().overlay_actions()


def back_to_home():
    _running.session().back_to_home()


def resume():
    _running.session().resume()


def quit_game():
    _running.session().quit()


def tag_shell(window_id: str):
    _running.session().tag_shell(window_id)


def tag_overlay(window_id: str):
    _running.session().tag_overlay(window_id)


def show_overlay(window_id: str, shown: bool, focus: bool | None = None):
    _running.session().show_overlay(window_id, shown, focus)


def in_front() -> bool:
    return _running.session().in_front()
