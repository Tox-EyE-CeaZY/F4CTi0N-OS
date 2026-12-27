"""Running apps/games under gamescope: several at once, a recents list, and "Back to Faction".

Gamescope shows exactly one base-layer app. The root window property GAMESCOPECTRL_BASELAYER_APPID
(list of app ids, first = focused) chooses which; each X window carries its app id in STEAM_GAME.
The shell window is tagged SHELL_APPID.

Several apps can run at once (Apple TV style). Each launch is tracked by its library id; tapping
an app that is already open brings it to the front instead of starting a second copy, and the
recents switcher (double-tap Home) lists what is open. Home leaves the app open behind the shell,
and after FREEZE_DELAY_S it is frozen (console-style suspend, freeze.py) unless it is playing music,
showing picture-in-picture or downloading; it is thawed the moment it comes back to the front.

Steam is special: under `gamescope -e` the Steam client is the session controller. It writes the
base-layer focus itself and its own overlay windows (STEAM_OVERLAY) take the keyboard whenever they
set STEAM_INPUT_FOCUS, even while invisible. While the shell should be in front, a guard keeps the
focus on the shell and takes input focus away from overlay windows that aren't ours, so the remote
keeps driving Faction after leaving Steam.

All X calls go through `xprop`/`xwininfo` on the gamescope Xwayland display and are best-effort:
outside gamescope they are no-ops.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import re
import signal
import subprocess
import threading
import time
import zlib
from pathlib import Path
from typing import Callable

from .freeze import Freezer, runtime_dir as freeze_runtime_dir

log = logging.getLogger(__name__)

SHELL_APPID = 7690001  # arbitrary, outside Steam's appid range in practice
STEAM_CLIENT_APPID = 769          # Steam tags its own (Big Picture) windows with this
STEAM_BIGPICTURE_ID = "steam:bigpicture"
STEAM_GAME_GRACE_S = 120.0        # a Steam game may take this long before its process shows up
HANDOFF_GRACE_S = 8.0             # an app whose launcher handed off (Chromium) gets this long to show a window
STEAM_QUIT_GRACE_S = 10.0         # `steam -shutdown`, then kill what is left
STEAM_STUCK_S = 8.0               # Steam client gone but its helpers still up: "Shutting down Steam" hang
GUARD_INTERVAL_S = 1.5
LATE_WINDOW_S = 1200.0           # after the launch watch, keep looking this long for a window (first-run downloads)
LATE_WINDOW_POLL_S = 2.0
FREEZE_DELAY_S = 3.0             # behind Faction this long before an app is frozen (quick Home-and-back stays cheap)
FREEZE_CHECK_S = 3.0             # how often apps behind Faction are looked at (music stopped? download done?)
DOWNLOAD_ACTIVE_S = 30.0         # a partial download written to this recently = still downloading
Runner = Callable[[list[str]], "subprocess.CompletedProcess"]

# xwininfo: WxH+x+y  +x+y; off-screen windows print "+-100+-100"
_GEOM_RE = re.compile(r"\s(\d+)x(\d+)[+-]-?\d+[+-]-?\d+\s+[+-]-?\d+[+-]-?\d+\s*$")
_PROP_RE = re.compile(r"^([A-Z_]+)\([A-Z_]+\)\s*=\s*(.*)$")


def _run(argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(argv, 1, "", "")


_freeze_cache: tuple[float, bool] = (-1e9, True)


def _freeze_setting() -> bool:
    """Settings: apps.freeze_on_home (default on). Read at most every 5 s."""
    global _freeze_cache
    now = time.monotonic()
    if now - _freeze_cache[0] > 5.0:
        on = True
        try:
            from faction.common import settings
            on = settings.load().get("apps.freeze_on_home", True) not in (False, "false", "off", 0)
        except Exception:
            pass
        _freeze_cache = (now, on)
    return _freeze_cache[1]


def is_android_entry(entry: dict) -> bool:
    return entry.get("id") in ("builtin:waydroid", "builtin:android") or entry.get("type") == "android" \
        or "waydroid" in " ".join(map(str, entry.get("exec") or []))


def is_steam_client(entry: dict | None) -> bool:
    return bool(entry) and entry.get("id") == STEAM_BIGPICTURE_ID


def appid_for(entry: dict) -> int:
    """Stable 32-bit id for gamescope focus. Steam games use their real appid."""
    if is_steam_client(entry):
        return STEAM_CLIENT_APPID
    if entry.get("steam_appid"):
        return int(entry["steam_appid"])
    return (zlib.crc32(entry["id"].encode()) & 0x7FFFFFFF) | 0x40000000


# ------------------------------------------------------------------ processes (/proc)
def _proc_cmdlines(root: str = "/proc") -> dict[int, list[str]]:
    """pid -> argv for this user's processes."""
    out: dict[int, list[str]] = {}
    uid = os.getuid()
    try:
        names = os.listdir(root)
    except OSError:
        return out
    for name in names:
        if not name.isdigit():
            continue
        try:
            if os.stat(f"{root}/{name}").st_uid != uid:
                continue
            with open(f"{root}/{name}/cmdline", "rb") as f:
                raw = f.read()
        except OSError:
            continue
        if raw:
            out[int(name)] = [a.decode(errors="replace") for a in raw.rstrip(b"\0").split(b"\0")]
    return out


def steam_client_pids(procs: dict[int, list[str]]) -> list[int]:
    """The Steam client itself (ubuntu12_32/steam), not the `steam` wrapper script."""
    return [p for p, argv in procs.items() if argv and argv[0].endswith("ubuntu12_32/steam")]


def steam_helper_pids(procs: dict[int, list[str]]) -> list[int]:
    """Everything Steam leaves behind when the client hangs on its way out."""
    keys = ("steamwebhelper", "/ubuntu12_32/", "/ubuntu12_64/", "steam-runtime", "reaper SteamLaunch")
    return [p for p, argv in procs.items() if argv and any(k in " ".join(argv[:3]) for k in keys)]


def steam_game_pids(procs: dict[int, list[str]], appid: int) -> list[int]:
    tag = f"AppId={appid}"
    return [p for p, argv in procs.items() if tag in argv or any(a == tag for a in argv)]


class App:
    """One running thing: a game, Steam, the browser, a web app, a video."""

    def __init__(self, entry: dict, proc, now: float, snapshot: set[str]):
        self.entry, self.proc, self.started_at = entry, proc, now
        self.appid = appid_for(entry)
        self.windows: set[str] = set()      # X windows we tagged for it (still open)
        self.preview = ""
        self.had_windows = False
        self.snapshot = snapshot             # windows that existed before it started
        self.exited_at: float | None = None
        self.game_seen = False               # Steam game: its process showed up once
        self.client_seen = False             # Big Picture: the Steam client showed up once
        self.stuck_since: float | None = None
        self.rejected: set[str] = set()      # windows known not to be its own (skip re-reading them)
        self.rejected_handed_off = False     # rejected was built before the launcher handed off
        self.main_seen = False               # a window big enough to be the app itself got tagged
        self.bg_since: float | None = None   # when it last went behind Faction or another app
        self.keep_reason = ""                # why it isn't frozen right now ("" = nothing said yet)
        self.hidden = False                  # preloaded (faction.preload): never shown yet, not in recents

    @property
    def id(self) -> str:
        return self.entry["id"]

    def proc_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None


class Session:
    """One per shell process. launch -> started(); Home -> back_to_home(); resume(id); quit(id)."""

    def __init__(self, runner: Runner = _run, env: dict | None = None, watch: bool = True,
                 clock: Callable[[], float] = time.monotonic,
                 procs: Callable[[], dict[int, list[str]]] = _proc_cmdlines,
                 kill: Callable[[int, int], None] = os.kill, freezer: Freezer | None = None):
        self._run = runner
        self._watch = watch
        self._clock, self._procs, self._kill = clock, procs, kill
        self.env = os.environ if env is None else env
        self.apps: dict[str, App] = {}
        self.order: list[str] = []          # most recently shown first
        self.front: str | None = None       # the app on screen; None = the shell
        self.shell_wid: str | None = None
        self.overlay_wid: str | None = None
        self._saved_layer: list[int] | None = None   # Steam's own focus list, restored on resume
        self._overlays: dict[str, bool] = {}           # window -> is a STEAM_OVERLAY (cache)
        self._lock = threading.RLock()
        self._guard: threading.Thread | None = None
        self.freezer = freezer if freezer is not None else Freezer()
        self._freeze_thread: threading.Thread | None = None
        # Set by the shell: (entry, pids) -> reason to keep this app running ("playing", "pip"), or "".
        self.keep_running: Callable[[dict, set[int]], str] | None = None
        # Set by the shell: is freezing on? Default: the apps.freeze_on_home setting.
        self.freeze_enabled: Callable[[], bool] = _freeze_setting

    # ----- compatibility: the front app -----
    @property
    def in_game(self) -> bool:
        return self.front is not None

    @property
    def entry(self) -> dict | None:
        a = self._current()
        return a.entry if a else None

    @property
    def proc(self):
        a = self._current()
        return a.proc if a else None

    @property
    def appid(self) -> int | None:
        a = self._current()
        return a.appid if a else None

    def _current(self) -> App | None:
        if self.front in self.apps:
            return self.apps[self.front]
        return self.apps[self.order[0]] if self.order else None

    # ----- gamescope plumbing -----
    def _x(self, argv: list[str]) -> subprocess.CompletedProcess:
        disp = self.env.get("DISPLAY")
        return self._run(argv + (["-display", disp] if disp else []))

    def available(self) -> bool:
        return bool(self.env.get("GAMESCOPE_WAYLAND_DISPLAY")) or \
            self.env.get("XDG_CURRENT_DESKTOP", "").lower() == "gamescope"

    def set_focus(self, appids: list[int]) -> None:
        if not self.available():
            return
        self._x(["xprop", "-root", "-f", "GAMESCOPECTRL_BASELAYER_APPID", "32c", "-set",
                 "GAMESCOPECTRL_BASELAYER_APPID", ",".join(str(a) for a in appids)])

    def focus_list(self) -> list[int]:
        out = self._x(["xprop", "-root", "GAMESCOPECTRL_BASELAYER_APPID"]).stdout or ""
        m = _PROP_RE.match(out.strip())
        if not m:
            return []
        return [int(v) for v in re.findall(r"\d+", m.group(2))]

    def tag_window(self, window_id: str, appid: int) -> None:
        self._x(["xprop", "-id", window_id, "-f", "STEAM_GAME", "32c", "-set", "STEAM_GAME", str(appid)])

    def tag_shell(self, window_id: str) -> None:
        """Shell calls this once with its own X window id (hex or decimal)."""
        self.shell_wid = window_id
        self.tag_window(window_id, SHELL_APPID)
        self.set_focus([SHELL_APPID])

    def windows(self) -> list[tuple[str, int, int]]:
        """Top-level windows: (id, width, height); size 0 when xwininfo didn't print one."""
        out = self._x(["xwininfo", "-root", "-children"]).stdout or ""
        res = []
        for line in out.splitlines():
            if not line.strip().startswith("0x"):
                continue
            m = _GEOM_RE.search(line)
            wid = line.split()[0]
            w, h = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
            res.append((wid, w, h))
        return res

    def props(self, wid: str, *names: str) -> dict[str, int | None]:
        out = self._x(["xprop", "-id", wid, *names]).stdout or ""
        vals: dict[str, int | None] = dict.fromkeys(names)
        for line in out.splitlines():
            m = _PROP_RE.match(line.strip())
            if m and m.group(1) in vals:
                try:
                    vals[m.group(1)] = int(m.group(2).split(",")[0].strip(), 0)
                except ValueError:
                    pass
        return vals

    def _ours(self, wid: str) -> bool:
        return wid in (self.shell_wid, self.overlay_wid)

    # ----- menus on top of the running app -----
    # The shell's second, transparent window is a gamescope overlay (STEAM_OVERLAY, like Steam's own
    # in-game overlay): gamescope draws it over whatever app is focused, and while STEAM_INPUT_FOCUS
    # is set it gets the keys. Hidden = opacity 0 and no input focus, so the app keeps its input.
    OPAQUE = 0xFFFFFFFF

    def tag_overlay(self, window_id: str) -> None:
        """Shell calls this once, before the overlay window is ever shown."""
        if not self.available():
            return
        self.overlay_wid = window_id
        self._x(["xprop", "-id", window_id, "-f", "STEAM_OVERLAY", "32c", "-set", "STEAM_OVERLAY", "1"])
        self.show_overlay(window_id, False)

    def show_overlay(self, window_id: str, shown: bool, focus: bool | None = None) -> None:
        """shown = drawn over the app; focus = it also takes the keys (default: same as shown).
        shown without focus is for the volume HUD: on screen while the app keeps the remote."""
        if not self.available():
            return
        focus = shown if focus is None else (focus and shown)
        # input first when giving it back, opacity first when showing: never an invisible window holding the keys
        props = [("_NET_WM_WINDOW_OPACITY", self.OPAQUE if shown else 0), ("STEAM_INPUT_FOCUS", int(focus))]
        for name, value in (props if focus else props[::-1]):
            self._x(["xprop", "-id", window_id, "-f", name, "32c", "-set", name, str(value)])

    def release_foreign_input(self) -> int:
        """Gamescope gives the keyboard to any STEAM_OVERLAY window with STEAM_INPUT_FOCUS set, even an
        invisible one. Steam leaves its overlay holding it (Guide on a pad opens Steam's menu), so after
        Home the shell was on screen but the remote drove Steam. Take it back. Returns windows fixed."""
        if not self.available():
            return 0
        fixed = 0
        seen = set()
        for wid, _w, _h in self.windows():
            seen.add(wid)
            if self._ours(wid):
                continue
            if wid not in self._overlays:
                self._overlays[wid] = bool(self.props(wid, "STEAM_OVERLAY").get("STEAM_OVERLAY"))
            if not self._overlays[wid]:
                continue
            if self.props(wid, "STEAM_INPUT_FOCUS").get("STEAM_INPUT_FOCUS"):
                self._x(["xprop", "-id", wid, "-f", "STEAM_INPUT_FOCUS", "32c", "-set", "STEAM_INPUT_FOCUS", "0"])
                log.info("took input focus back from overlay window %s", wid)
                fixed += 1
        for wid in list(self._overlays):
            if wid not in seen:
                del self._overlays[wid]
        return fixed

    def in_front(self) -> bool:
        """An app/game is running and showing (not 'Back to Faction'), and gamescope can overlay it."""
        if not self.available():
            return False
        with self._lock:
            self.prune()
            return self.front is not None

    def front_id(self) -> str | None:
        """Id of the app on screen (e.g. "builtin:browser"), or None when the shell is in front."""
        if not self.available():
            return None
        with self._lock:
            self.prune()
            return self.front

    # ----- window tagging -----
    def _tree_pids(self, root: int) -> set[int]:
        pids, frontier = {root}, [root]
        while frontier:
            p = frontier.pop()
            try:
                kids = open(f"/proc/{p}/task/{p}/children").read().split()
            except OSError:
                continue
            for k in map(int, kids):
                if k not in pids:
                    pids.add(k)
                    frontier.append(k)
        return pids

    @staticmethod
    def _inner_pid(pid: int) -> int | None:
        """The pid a process sees for itself inside its own PID namespace, or None outside one.
        Flatpak apps (Google Chrome for Paramount+) run in a bwrap PID namespace and put that
        inner pid in _NET_WM_PID, so it never matches the host pids of the launch's tree."""
        try:
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith("NSpid:"):
                        ids = line.split()[1:]
                        return int(ids[-1]) if len(ids) > 1 else None
        except (OSError, ValueError):
            pass
        return None

    def _app(self, key=None) -> App | None:
        if isinstance(key, App):
            return key
        if key is None:
            return self._current()
        if isinstance(key, str):
            return self.apps.get(key)
        return next((a for a in self.apps.values() if a.proc is key), None)

    def tag_game_windows(self, key=None) -> int:
        """Tag X windows of an app that nobody tagged. Its own process tree's windows first; if the
        launcher handed off to an already-running process and exited (a Chromium web app while the
        browser is open), new untagged windows that appeared since it started. Returns how many
        windows it tagged this time (windows already tagged for the app aren't read again)."""
        app = self._app(key)
        if app is None or not self.available() or app.entry.get("source") == "steam" or is_steam_client(app.entry):
            return 0
        pids = self._tree_pids(app.proc.pid) if app.proc is not None else set()
        # Sandboxed (Flatpak) processes of this launch, by the pid they report from inside their
        # namespace. Those numbers are small and repeat across sandboxes, so they only count for
        # windows that appeared after the launch.
        inner = {i for i in map(self._inner_pid, pids) if i is not None}
        handed_off = app.entry.get("kind") == "app" and not app.proc_alive()
        # one browser process can own the windows of several open apps: never take another's
        others = {a.appid for a in self.apps.values() if a is not app}
        claimed = set().union(*(a.windows for a in self.apps.values() if a is not app))
        if handed_off and not app.rejected_handed_off:
            app.rejected.clear()             # foreign-looking windows may be adoptable now
            app.rejected_handed_off = True
        n = 0
        for wid, w, h in self.windows():
            if self._ours(wid) or wid in claimed or wid in app.rejected or wid in app.windows:
                continue
            p = self.props(wid, "STEAM_GAME", "_NET_WM_PID")
            if p.get("STEAM_GAME") in others:
                continue
            mine = p.get("_NET_WM_PID") in pids or (p.get("_NET_WM_PID") in inner and wid not in app.snapshot)
            adopt = (handed_off and not mine and wid not in app.snapshot and p.get("STEAM_GAME") is None
                     and (w == 0 or (w >= 320 and h >= 240)))
            if mine or adopt:
                if p.get("STEAM_GAME") != app.appid:
                    self.tag_window(wid, app.appid)
                app.windows.add(wid)
                app.had_windows = True
                if w == 0 or (w >= 320 and h >= 240):     # 0 = xwininfo printed no size
                    app.main_seen = True
                n += 1
            elif p.get("_NET_WM_PID") is not None and (not handed_off or wid in app.snapshot):
                # A window's owner never changes: don't fork xprop for it again on every poll.
                # (No _NET_WM_PID yet = maybe just created; size can change, so those stay.)
                app.rejected.add(wid)
        return n

    # ----- lifecycle -----
    def started(self, entry: dict, proc) -> None:
        with self._lock:
            snapshot = set()
            if self.available() and entry.get("source") != "steam" and not is_steam_client(entry):
                snapshot = {w for w, _a, _b in self.windows()}
            app = App(entry, proc, self._clock(), snapshot)
            self.apps[app.id] = app
            self._show(app.id)
        if self._watch and self.available() and entry.get("source") != "steam" and not is_steam_client(entry):
            threading.Thread(target=self.watch_windows, args=(app,), daemon=True).start()

    PRELOAD_MARKER = "android-preloaded"   # waydroid-launch stays quiet (no failure toasts) while it exists

    def preload(self, entry: dict, proc) -> None:
        """Started in the background (faction.preload): its windows get tagged but it isn't shown,
        it isn't in the recents and it doesn't hold back updates until it is opened (resume). It
        counts as behind Faction from the start, so it is frozen once it's ready."""
        with self._lock:
            snapshot = {w for w, _a, _b in self.windows()} if self.available() else set()
            app = App(entry, proc, self._clock(), snapshot)
            app.hidden = True
            app.bg_since = self._clock()
            self.apps[app.id] = app
            if self._is_android(app):
                self._marker(True)
            self.set_focus(self._stack())
        self._start_freezer()
        if self._watch and self.available():
            threading.Thread(target=self.watch_windows, args=(app,), daemon=True).start()

    def hidden_ids(self) -> list[str]:
        with self._lock:
            self.prune()
            return [i for i, a in self.apps.items() if a.hidden]

    def _marker(self, on: bool) -> None:
        f = freeze_runtime_dir() / self.PRELOAD_MARKER
        try:
            if on:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("1\n")
            else:
                f.unlink(missing_ok=True)
        except OSError:
            pass

    # Poll fast while an app is most likely to put up its window, then back off. Each poll is one
    # xwininfo plus one xprop per window not seen before, so the fast phase stays cheap.
    WATCH_SCHEDULE = ((3.0, 0.1), (10.0, 0.25), (90.0, 1.0))   # (until s after start, interval s)

    def watch_windows(self, key, tries: int | None = None, sleep: Callable[[float], None] = time.sleep) -> bool:
        """New windows carry no STEAM_GAME tag, so gamescope keeps showing the shell and the app
        looks like it never opened. Tag them as they appear (slow apps take 10-30 s), then focus.
        Polls every 0.1 s at first (a window shows up within a frame or two of being mapped).

        Keeps watching until a window big enough to be the app itself is tagged: Chromium first
        creates small helper windows (its 10x10 client leader, off screen). The fast poll catches
        those alone, and stopping there left the real window untagged, so gamescope kept showing the
        shell while YouTube played behind it."""
        app = self._app(key)
        if app is None:
            return False
        waited, n = 0.0, 0
        limit = self.WATCH_SCHEDULE[-1][0]
        while (tries is None and waited < limit) or (tries is not None and n < tries):
            n += 1
            with self._lock:
                if self.apps.get(app.id) is not app:
                    return False
                if self.tag_game_windows(app):
                    if self.front == app.id:
                        self.set_focus(self._stack())
                    if app.main_seen:
                        log.info("launch %s: window on screen %.2f s after start",
                                 app.id, self._clock() - app.started_at)
                        return True
            step = next((iv for until, iv in self.WATCH_SCHEDULE if waited < until), 1.0)
            sleep(step)
            waited += step
        if app.had_windows:
            log.warning("launch %s: only small windows after %.0f s", app.id, waited)
            return True
        log.warning("launch %s: no window after %.0f s", app.id, waited)
        with self._lock:
            # Nothing on screen: stop treating it as the app in front. Otherwise every menu and toast
            # went to the overlay window "over" an app that isn't there, and the focus list kept
            # pointing gamescope at a window that never came (the remote then reached nothing).
            if self.front == app.id and self.apps.get(app.id) is app:
                log.info("launch %s: Faction back in front", app.id)
                self._show(None)
                self.release_foreign_input()
        self._start_guard()
        # Slow first launches (Android downloading its image, Paramount+ installing Chrome) still put
        # their window up later: keep looking, slowly, and bring it to the front when it comes.
        return self.watch_late(app, sleep=sleep, tries=None if tries is None else 0)

    def watch_late(self, app, sleep: Callable[[float], None] = time.sleep, tries: int | None = None) -> bool:
        """Poll every LATE_WINDOW_POLL_S for up to LATE_WINDOW_S while the app is still open. When its
        window appears, tag it and show it, unless another app was opened in the meantime."""
        waited, n = 0.0, 0
        while (tries is None and waited < LATE_WINDOW_S) or (tries is not None and n < tries):
            n += 1
            sleep(LATE_WINDOW_POLL_S)
            waited += LATE_WINDOW_POLL_S
            with self._lock:
                self.prune()
                if self.apps.get(app.id) is not app:
                    return False                 # quit or gone
                if self.tag_game_windows(app) and app.main_seen:
                    log.info("launch %s: window on screen %.0f s after start (late)", app.id,
                             self._clock() - app.started_at)
                    if self.front is None and not app.hidden:
                        self._show(app.id)
                    else:
                        self.set_focus(self._stack())
                    return True
        return False

    def _stack(self) -> list[int]:
        """Focus list: the front app (or the shell), then the shell, then the rest by recency."""
        ids = []
        if self.front in self.apps:
            ids.append(self.apps[self.front].appid)
        ids.append(SHELL_APPID)
        ids += [self.apps[i].appid for i in self.order if i != self.front and i in self.apps
                and not self.apps[i].hidden]
        out = []
        for a in ids:
            if a not in out:
                out.append(a)
        return out

    def _show(self, app_id: str | None) -> None:
        if self.front and self.front != app_id and self.available() and self.env.get("DISPLAY"):
            from .preview import capture

            previous = self.apps.get(self.front)
            if previous:
                excluded = {int(str(w), 0) for w in (self.shell_wid, self.overlay_wid)
                            if w and re.fullmatch(r"0x[0-9a-fA-F]+|[0-9]+", str(w))}
                previous.preview = capture(self.env["DISPLAY"], previous.appid, excluded)
        if self.front and self.front != app_id and self.front in self.apps:
            self.apps[self.front].bg_since = self._clock()
        if app_id and app_id in self.apps:
            shown = self.apps[app_id]
            if shown.hidden:
                shown.hidden = False
                log.info("%s: preloaded, now opened", app_id)
                if self._is_android(shown):
                    self._marker(False)
            self._thaw(shown)
        self.front = app_id
        if app_id:
            if app_id in self.order:
                self.order.remove(app_id)
            self.order.insert(0, app_id)
        self.set_focus(self._stack())
        if any(i != self.front for i in self.apps):
            self._start_freezer()

    def alive(self, app: App, procs: dict[int, list[str]] | None = None) -> bool:
        now = self._clock()
        src = app.entry.get("source")
        if is_steam_client(app.entry):
            procs = self._procs() if procs is None else procs
            client = bool(steam_client_pids(procs))
            app.client_seen = app.client_seen or client
            if client:
                app.stuck_since = None
                return True
            if app.proc_alive() and not app.client_seen:
                return True               # still starting
            if app.client_seen and steam_helper_pids(procs):
                # client exited but its web helper is frozen on "Shutting down Steam"
                app.stuck_since = app.stuck_since or now
                if now - app.stuck_since < STEAM_STUCK_S:
                    return True
                log.warning("Steam hung while shutting down; killing what's left")
                self._kill_pids(steam_helper_pids(procs), signal.SIGKILL)
            self._killpg(app, signal.SIGKILL)
            return False
        if src == "steam":
            procs = self._procs() if procs is None else procs
            if steam_game_pids(procs, app.appid):
                app.game_seen = True
                return True
            return not app.game_seen and now - app.started_at < STEAM_GAME_GRACE_S
        if src in ("heroic", "lutris"):
            return True                   # the launcher owns the game; it stays until quit
        if app.proc_alive():
            return True
        if app.exited_at is None:
            app.exited_at = now
        if app.windows:
            live = {w for w, _a, _b in self.windows()}
            app.windows &= live
            if app.windows:
                return True
        # handed off (Chromium): give its window a moment to appear before calling it closed
        return app.entry.get("kind") == "app" and not app.had_windows and now - app.exited_at < HANDOFF_GRACE_S \
            and self.available()

    def prune(self) -> None:
        """Forget apps that have closed. If the one on screen closed, the shell comes back."""
        with self._lock:
            if not self.apps:
                return
            needs_procs = any(a.entry.get("source") == "steam" or is_steam_client(a.entry)
                              for a in self.apps.values())
            procs = self._procs() if needs_procs else None
            gone = [i for i, a in list(self.apps.items()) if not self.alive(a, procs)]
            for i in gone:
                if self.apps[i].hidden:
                    self._marker(False)
                if self.freezer.is_frozen(i):
                    self.freezer.thaw(i)         # Android: unfreeze the container it leaves behind
                self.apps.pop(i, None)
                if i in self.order:
                    self.order.remove(i)
            if gone:
                if self.front in gone:
                    self.front = None
                self.set_focus(self._stack())

    def running(self) -> dict | None:
        """The app on screen, else the most recent one still open, else None."""
        with self._lock:
            self.prune()
            a = self._current()
            return a.entry if a else None

    def is_running(self, app_id: str) -> bool:
        with self._lock:
            self.prune()
            return app_id in self.apps

    def list_running(self) -> list[dict]:
        """Recents: what is open, most recently shown first."""
        with self._lock:
            self.prune()
            return [dict(self.apps[i].entry, front=(i == self.front),
                         **({"preview": self.apps[i].preview} if self.apps[i].preview else {}))
                    for i in self.order if i in self.apps and not self.apps[i].hidden]

    def back_to_home(self) -> None:
        """'Back to Faction': show the shell on top; apps keep running (audio continues)."""
        with self._lock:
            cur = self.apps.get(self.front) if self.front else None
            if cur is not None and is_steam_client(cur.entry) and self.available():
                # Steam may have a game of its own in front; remember Steam's list to restore it
                layer = [a for a in self.focus_list() if a != SHELL_APPID]
                self._saved_layer = layer or None
            self._show(None)
            self.release_foreign_input()
        self._start_guard()

    def resume(self, app_id: str | None = None) -> bool:
        with self._lock:
            self.prune()
            if app_id is None:
                app_id = self.order[0] if self.order else None
            app = self.apps.get(app_id) if app_id else None
            if app is None:
                return False
            self.tag_game_windows(app)
            saved, self._saved_layer = self._saved_layer, None
            self._show(app.id)
            if is_steam_client(app.entry) and saved and STEAM_CLIENT_APPID in saved:
                self.set_focus(saved + [SHELL_APPID])
            return True

    # ----- guard while the shell is in front -----
    def _start_guard(self) -> None:
        if not self._watch or not self.available():
            return
        with self._lock:
            if self._guard is not None and self._guard.is_alive():
                return
            self._guard = threading.Thread(target=self.guard, daemon=True)
            self._guard.start()

    def guard(self, sleep: Callable[[float], None] = time.sleep, max_ticks: int = 1 << 30) -> int:
        """While the shell should be on screen and apps run behind it: keep it focused (Steam writes the
        focus list itself) and keep Steam's overlays from holding the keys. Ends when an app comes to
        the front or nothing is open. Returns ticks run."""
        ticks = 0
        while ticks < max_ticks:
            with self._lock:
                self.prune()
                if self.front is not None or all(a.hidden for a in self.apps.values()):
                    return ticks
                layer = self.focus_list()
                if layer and layer[0] != SHELL_APPID:
                    log.info("focus list changed to %s while Faction is in front; taking it back", layer)
                    if any(a.appid == layer[0] and is_steam_client(a.entry) for a in self.apps.values()) \
                            or layer[0] not in {a.appid for a in self.apps.values()}:
                        self._saved_layer = layer
                    self.set_focus(self._stack())
                self.release_foreign_input()
            ticks += 1
            sleep(GUARD_INTERVAL_S)
        return ticks

    # ----- freezing apps behind Faction (freeze.py) -----
    def _thaw(self, app: App) -> None:
        """Before an app is shown or quit. Android is always asked to unfreeze: it may have
        frozen itself while it slept."""
        app.keep_reason = ""
        if self.freezer.is_frozen(app.id):
            self.freezer.thaw(app.id)
        elif self._is_android(app):
            self.freezer.unfreeze_android()

    @staticmethod
    def _cmdline(pid: int) -> list[str]:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return [a.decode(errors="replace") for a in f.read().rstrip(b"\0").split(b"\0")]
        except OSError:
            return []

    def thaw_android(self, hold_s: float = 0.0) -> None:
        """Before anything new opens in Android (an Android app's own tile): a frozen container
        would leave its launch hanging on binder. hold_s: Android stays behind Faction meanwhile
        (the shell switches it to the app before showing it), so keep the freezer off it that long."""
        with self._lock:
            if hold_s > 0:
                for app in self.apps.values():
                    if app.id != self.front and self._is_android(app):
                        app.bg_since = self._clock() + hold_s
            for app in list(self.apps.values()):
                if self.freezer.is_frozen(app.id) and self._is_android(app):
                    self._thaw(app)
                    return
            self.freezer.unfreeze_android()

    def _is_android(self, app: App) -> bool:
        if is_android_entry(app.entry):
            return True
        if not app.proc_alive():
            return False
        return any(any(a.endswith("waydroid-launch") for a in self._cmdline(p)[:2])
                   for p in self._tree_pids(app.proc.pid))

    def freeze_targets(self, app: App) -> tuple[set[int], bool]:
        """(pids to stop, whether it is Android). Steam itself (Big Picture) keeps running for its
        downloads; only the games it started (under Steam's reaper) are frozen."""
        if self._is_android(app):
            return set(), True        # the container is frozen; cage and the waydroid client stay up
        src = app.entry.get("source")
        if is_steam_client(app.entry):
            roots = [p for p, argv in self._procs().items()
                     if argv and argv[0].endswith("reaper") and "SteamLaunch" in argv]
        elif src == "steam":
            roots = steam_game_pids(self._procs(), app.appid)
        elif app.proc_alive():
            roots = [app.proc.pid]
        else:
            roots = []            # a window inside another app's process (web app in the browser)
        pids: set[int] = set()
        for r in roots:
            pids |= self._tree_pids(r)
        return pids, False

    ANDROID_READY = "/var/lib/waydroid/faction-android-home"   # waydroid-setup writes it once Android is up

    def _ready_to_freeze(self, app: App) -> bool:
        if self._is_android(app):
            # never mid-boot: the setup's own waits (controllers, Home key) would run out frozen
            return os.path.exists(self.ANDROID_READY)
        if is_steam_client(app.entry):
            return app.client_seen or app.proc_alive()
        if app.entry.get("source") == "steam":
            return app.game_seen
        return app.main_seen          # still starting (first-run download, installing Chrome): leave it

    @staticmethod
    def _downloading(home: str | None = None) -> bool:
        """A browser download in progress: Chromium's .crdownload / Firefox's .part, written lately."""
        d = Path(home or os.path.expanduser("~")) / "Downloads"
        try:
            now = time.time()
            for f in d.iterdir():
                if f.suffix in (".crdownload", ".part") and now - f.stat().st_mtime < DOWNLOAD_ACTIVE_S:
                    return True
        except OSError:
            pass
        return False

    def _native_audio(self, pids: set[int]) -> bool:
        """A native PipeWire client of these pids is playing. A stopped native client stalls the
        whole PipeWire graph (other apps' sound loops; pipewire issue #3847), so it isn't frozen.
        Clients going through pipewire-pulse (Chromium, Proton, most SDL2 games) just underrun."""
        if not pids:
            return False
        out = self._run(["pw-dump", "--no-colors"]).stdout or ""
        try:
            objs = json.loads(out) if out.strip() else []
        except ValueError:
            return False
        for o in objs if isinstance(objs, list) else []:
            info = o.get("info") or {}
            props = info.get("props") or {}
            if o.get("type") != "PipeWire:Interface:Node" or info.get("state") != "running":
                continue
            if not str(props.get("media.class", "")).startswith("Stream/Output/Audio"):
                continue
            if props.get("client.api") == "pipewire-pulse":
                continue
            try:
                if int(props.get("application.process.id", -1)) in pids:
                    return True
            except (TypeError, ValueError):
                pass
        return False

    def keep_reason(self, app: App, pids: set[int]) -> str:
        """Why this app stays running behind Faction, or "" to freeze it."""
        if not self._ready_to_freeze(app):
            return "starting"
        if app.entry.get("kind") == "app" and self._downloading():
            return "downloading"
        if self.keep_running is not None:
            try:
                inner = {i for i in map(self._inner_pid, pids) if i is not None}   # Flatpak's own view
                why = self.keep_running(app.entry, pids | inner)
            except Exception as e:           # the shell's hook must never break freezing
                log.debug("keep_running hook: %s", e)
                why = ""
            if why:
                return why
        if self._native_audio(pids):
            return "native audio"
        return ""

    def freeze_tick(self) -> int:
        """Freeze every app that has been behind Faction or another app for FREEZE_DELAY_S and has
        no reason to keep running. Returns how many apps are still running in the background (left
        to look at again later)."""
        with self._lock:
            self.prune()
            if not self.available() or not self.freeze_enabled():
                return 0
            now = self._clock()
            waiting = 0
            for app in list(self.apps.values()):
                if app.id == self.front or self.freezer.is_frozen(app.id):
                    continue
                waiting += 1
                if app.bg_since is None or now - app.bg_since < FREEZE_DELAY_S:
                    continue
                pids, android = self.freeze_targets(app)
                if not pids and not android:
                    app.keep_reason = app.keep_reason or "nothing to freeze"
                    continue
                why = self.keep_reason(app, pids)
                if why:
                    if why != app.keep_reason:
                        log.info("%s keeps running behind Faction: %s", app.id, why)
                    app.keep_reason = why
                    continue
                if self.freezer.freeze(app.id, pids, android):
                    waiting -= 1
            return waiting

    def _start_freezer(self) -> None:
        if not self._watch or not self.available():
            return
        with self._lock:
            if self._freeze_thread is not None and self._freeze_thread.is_alive():
                return
            self._freeze_thread = threading.Thread(target=self._freeze_loop, name="faction-freeze", daemon=True)
            self._freeze_thread.start()

    def _freeze_loop(self, sleep: Callable[[float], None] = time.sleep) -> None:
        while True:
            sleep(FREEZE_CHECK_S)
            try:
                if self.freeze_tick() == 0:
                    with self._lock:
                        if not any(i != self.front and not self.freezer.is_frozen(i) for i in self.apps):
                            self._freeze_thread = None
                            return
            except Exception:
                log.exception("freezing apps behind Faction failed")

    # ----- quitting -----
    def _killpg(self, app: App, sig: int) -> None:
        if app.proc is None or not app.proc_alive():
            return
        try:
            os.killpg(app.proc.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    SANDBOX_WRAPPERS = frozenset({"flatpak", "bwrap", "flatpak-bwrap", "xdg-dbus-proxy", "flatpak-session-helper"})

    @staticmethod
    def _comm(pid: int) -> str:
        try:
            with open(f"/proc/{pid}/comm") as f:
                return f.read().strip()
        except OSError:
            return ""

    @staticmethod
    def _alive(pid: int) -> bool:
        try:
            with open(f"/proc/{pid}/stat") as f:
                return f.read().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            return False

    def _sandboxed_pids(self, root: int) -> list[int]:
        """The real app processes under a sandbox wrapper: the first non-wrapper process down each
        branch of the launch's tree, when the tree's root is a wrapper. Empty otherwise."""
        if self._comm(root) not in self.SANDBOX_WRAPPERS:
            return []
        out, frontier = [], [root]
        while frontier:
            p = frontier.pop()
            try:
                kids = [int(k) for k in open(f"/proc/{p}/task/{p}/children").read().split()]
            except (OSError, ValueError):
                continue
            for k in kids:
                (frontier if self._comm(k) in self.SANDBOX_WRAPPERS else out).append(k)
        return out

    def _kill_pids(self, pids, sig: int) -> None:
        for p in pids:
            try:
                self._kill(p, sig)
            except (ProcessLookupError, PermissionError, OSError):
                pass

    def _wait(self, done: Callable[[], bool], grace_s: float) -> bool:
        end = time.monotonic() + grace_s
        while time.monotonic() < end:
            if done():
                return True
            time.sleep(0.2)
        return done()

    def quit(self, app_id: str | None = None, grace_s: float = 5.0) -> None:
        """Quit one app (default: the one on screen, else the most recent). Steam is asked to shut
        down first (`steam -shutdown`) and only killed if it hasn't gone after STEAM_QUIT_GRACE_S."""
        with self._lock:
            app = self.apps.get(app_id) if app_id else self._current()
            if app is None:
                return
        entry = app.entry
        with self._lock:
            self._thaw(app)                  # a stopped process can't act on SIGTERM
        if is_steam_client(entry):
            self._quit_steam(app)
        elif entry.get("source") == "steam":
            pids = steam_game_pids(self._procs(), app.appid)
            self._kill_pids(pids, signal.SIGTERM)
            if not self._wait(lambda: not steam_game_pids(self._procs(), app.appid), grace_s):
                self._kill_pids(steam_game_pids(self._procs(), app.appid), signal.SIGKILL)
        elif app.proc_alive():
            # A sandboxed app (Flatpak: flatpak run -> bwrap -> the app) must get the signal itself
            # and be given time to exit. Signalled only through the group, bwrap went first and
            # its die-with-parent SIGKILLed the app: Chrome never saved its cookies, and the
            # Paramount+ sign-in was gone on the next launch.
            inner = self._sandboxed_pids(app.proc.pid)
            if inner:
                self._kill_pids(inner, signal.SIGTERM)
                self._wait(lambda: not any(self._alive(p) for p in inner), grace_s)
            self._killpg(app, signal.SIGTERM)
            if not self._wait(lambda: not app.proc_alive(), grace_s):
                self._killpg(app, signal.SIGKILL)
        elif app.windows:
            self._close_adopted(app)
        with self._lock:
            if app.hidden:
                self._marker(False)
            self.apps.pop(app.id, None)
            if app.id in self.order:
                self.order.remove(app.id)
            if self.front == app.id:
                self.front = None
            if self.front is None and self._saved_layer and is_steam_client(entry):
                self._saved_layer = None
            self.set_focus(self._stack())
            if self.front is None:
                self.release_foreign_input()

    def _quit_steam(self, app: App) -> None:
        base = list(app.entry.get("exec") or ["steam"])
        base = base[:3] if base[:2] == ["flatpak", "run"] else base[:1]
        try:
            subprocess.Popen(base + ["-shutdown"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
        if self._wait(lambda: not steam_client_pids(self._procs()), STEAM_QUIT_GRACE_S):
            time.sleep(1.0)               # let the helpers follow it out
        left = steam_client_pids(self._procs()) + steam_helper_pids(self._procs())
        if left:
            log.warning("Steam didn't shut down in %ss; killing %d processes", STEAM_QUIT_GRACE_S, len(left))
            self._kill_pids(left, signal.SIGKILL)
        self._killpg(app, signal.SIGKILL)

    def _close_adopted(self, app: App) -> None:
        """A window that lives in another app's process (a web app inside the open browser): kill that
        process only if no other open app uses it; otherwise the window just leaves the recents."""
        owners = {self.props(w, "_NET_WM_PID").get("_NET_WM_PID") for w in app.windows} - {None}
        shared = set()
        for other in self.apps.values():
            if other is app:
                continue
            if other.proc_alive() and other.proc.pid in owners:
                shared.add(other.proc.pid)
            for w in other.windows:
                shared.add(self.props(w, "_NET_WM_PID").get("_NET_WM_PID"))
        self._kill_pids([p for p in owners if p not in shared], signal.SIGTERM)

    def overlay_actions(self) -> list[dict]:
        """What the in-game Guide overlay shows. Deliberately no 'Desktop' or window 'Close'."""
        e = self.running()
        if not e:
            return []
        return [{"id": "home", "label": "Back to Faction"},
                {"id": "quit", "label": f"Quit {e.get('title', 'game')}"}]


_session: Session | None = None


def session() -> Session:
    global _session
    if _session is None:
        _session = Session()
        if _session.available():
            # thaw whatever an earlier shell left frozen (crash, restart), and never leave
            # anything frozen behind when this one exits
            _session.freezer.recover()
            atexit.register(_session.freezer.thaw_all)
    return _session
