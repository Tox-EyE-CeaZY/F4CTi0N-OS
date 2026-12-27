"""Games & launchable apps for F4CTi0N (docs/ARCHITECTURE.md §5).

Shell-facing API (blocking; call from a worker thread):
- scan() -> [{id, title, subtitle, image, banner, source: steam|heroic|lutris|desktop|flatpak|custom,
              kind: game|app, last_played, action:{type:"game", id}, ...}]
- launch(entry_or_id) -> Popen       (LaunchError on lite tier for kind=game, or missing launcher)
- available() -> bool                 games usable on this device (full tier)
- candidates()                        every installed app not yet in the library (Add-to-Games picker)
- add_custom(title, exec) / add_custom(entry=candidate) ; remove_custom(id) ; hide(id, True|False)
- refresh_art()                       download missing covers/icons (background worker), then scan() again
- check_update(entry_or_id) -> {update, latest}   one Steam game, Steam closed (steam.CheckError if it can't tell)
Steam entries carry update_available (+ update_source "steam" = Steam's own manifest, "check" = our check).
Every entry always has image (cover 600x900), banner (16:9), icon: real art or a generated SVG.

In-game (gamescope, full tier). Several apps can be open at once (ingame.Session):
running() -> the app on screen, else the most recent open one, else None ; running_apps() -> recents,
most recent first, each with front: bool ; is_running(id) ; overlay_actions() -> [{id:"home",
label:"Back to Faction"}, {id:"quit", ...}] ; back_to_home() ; resume(id=None) ; quit_game(id=None) ;
tag_shell(x_window_id) once at shell start. preload(entry) starts one hidden (faction.preload),
hidden_ids() lists those not opened yet. Menus over the app: tag_overlay(x_window_id) once,
show_overlay(x_window_id, shown, focus=shown), in_front() -> True while an app is showing on top of the shell.
Apps behind Faction are frozen after a few seconds and thawed when shown or quit (freeze.py; setting
apps.freeze_on_home). The shell sets ingame.session().keep_running to keep music and PiP going.
"""
from __future__ import annotations

from .launcher import LaunchError, tier  # noqa: F401
from .library import add_custom, candidates, hide, refresh_art, remove_custom, scan  # noqa: F401
from . import launcher as _launcher, library as _library, ingame as _running


def check_update(entry: dict | str) -> dict:
    from . import steam
    g = _library.find(entry) if isinstance(entry, str) else entry
    if not g:
        raise steam.CheckError("This game isn't in the library any more")
    return steam.check_update(g)


def available() -> bool:
    return tier() == "full"


def launch(entry: dict | str):
    g = _library.find(entry) if isinstance(entry, str) else entry
    if not g:
        raise LaunchError(f"unknown entry {entry!r}")
    s = _running.session()
    # Already open: bring it to the front instead of starting a second copy (a second Chromium just
    # hands off to the first and exits, which looked like "nothing happens" or "waits until I close it").
    # Nothing else is closed: other apps, Steam and its games keep running behind (recents).
    if s.is_running(g["id"]) and s.resume(g["id"]):
        return s.apps[g["id"]].proc if g["id"] in s.apps else None
    if s.available() and _running.is_android_entry(g):
        s.thaw_android()
    proc = _launcher.launch(g)
    _library.mark_played(g["id"])
    s.started(g, proc)
    return proc


def preload(entry: dict):
    """Start an app in the background without showing it (faction.preload): not in the recents and
    not counted as open until resume()/launch() opens it; frozen once ready like any app behind Faction."""
    s = _running.session()
    if s.is_running(entry["id"]):
        return None
    proc = _launcher.launch(entry)
    s.preload(entry, proc)
    return proc


def hidden_ids() -> list[str]:
    """Preloaded apps that haven't been opened yet."""
    return _running.session().hidden_ids()


def running():
    return _running.session().running()


def running_apps() -> list[dict]:
    return _running.session().list_running()


def is_running(app_id: str) -> bool:
    return _running.session().is_running(app_id)


def overlay_actions():
    return _running.session().overlay_actions()


def back_to_home():
    _running.session().back_to_home()


def resume(app_id: str | None = None) -> bool:
    return _running.session().resume(app_id)


def quit_game(app_id: str | None = None):
    _running.session().quit(app_id)


def tag_shell(window_id: str):
    _running.session().tag_shell(window_id)


def tag_overlay(window_id: str):
    _running.session().tag_overlay(window_id)


def show_overlay(window_id: str, shown: bool, focus: bool | None = None):
    _running.session().show_overlay(window_id, shown, focus)


def in_front() -> bool:
    return _running.session().in_front()


def thaw_android(hold_s: float = 0.0) -> None:
    """Wake a paused Android without showing it, and keep it awake behind Faction for hold_s
    (an Android app's tile switches Android to the app before its window is shown)."""
    s = _running.session()
    if s.available():
        s.thaw_android(hold_s)


def front_id() -> str | None:
    return _running.session().front_id()
