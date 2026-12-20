"""Running-game tracking and the gamescope "Back to Faction" flow (full tier).

Gamescope shows exactly one base-layer app. The root window property GAMESCOPECTRL_BASELAYER_APPID
(list of app ids, first = focused) chooses which; each X window carries its app id in STEAM_GAME.
The shell window is tagged SHELL_APPID. Inside a game, the Guide/Home button opens the shell's
overlay, which offers only: "Back to Faction" (game keeps running, shell on top) and
"Quit game". No desktop/close buttons.

All X calls go through `xprop`/`xwininfo` on the gamescope Xwayland display and are best-effort:
outside gamescope they are no-ops. Verify on hardware.
"""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
import zlib
from typing import Callable

SHELL_APPID = 7690001  # arbitrary, outside Steam's appid range in practice
Runner = Callable[[list[str]], "subprocess.CompletedProcess"]


def _run(argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(argv, 1, "", "")


def appid_for(entry: dict) -> int:
    """Stable 32-bit id for gamescope focus. Steam games use their real appid."""
    if entry.get("steam_appid"):
        return int(entry["steam_appid"])
    return (zlib.crc32(entry["id"].encode()) & 0x7FFFFFFF) | 0x40000000


class Session:
    """One per shell process. launch() → back_to_home() ⇄ resume() → quit()."""

    def __init__(self, runner: Runner = _run, env: dict | None = None, watch: bool = True):
        self._run = runner
        self._watch = watch
        self.env = os.environ if env is None else env
        self.entry: dict | None = None
        self.proc: subprocess.Popen | None = None
        self.appid: int | None = None
        self.in_game = False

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

    def tag_window(self, window_id: str, appid: int) -> None:
        self._x(["xprop", "-id", window_id, "-f", "STEAM_GAME", "32c", "-set", "STEAM_GAME", str(appid)])

    def tag_shell(self, window_id: str) -> None:
        """Shell calls this once with its own X window id (hex or decimal)."""
        self.tag_window(window_id, SHELL_APPID)
        self.set_focus([SHELL_APPID])

    # ----- menus on top of the running app -----
    # The shell's second, transparent window is a gamescope overlay (STEAM_OVERLAY, like Steam's own
    # in-game overlay): gamescope draws it over whatever app is focused, and while STEAM_INPUT_FOCUS
    # is set it gets the keys. Hidden = opacity 0 and no input focus, so the app keeps its input.
    OPAQUE = 0xFFFFFFFF

    def tag_overlay(self, window_id: str) -> None:
        """Shell calls this once, before the overlay window is ever shown."""
        if not self.available():
            return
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

    def in_front(self) -> bool:
        """An app/game is running and showing (not 'Back to Faction'), and gamescope can overlay it."""
        return self.available() and self.in_game and self.running() is not None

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

    def tag_game_windows(self) -> int:
        """Tag X windows of our launched process tree that Steam didn't tag. Returns count."""
        if not self.proc or not self.available() or self.entry.get("source") == "steam":
            return 0
        pids = self._tree_pids(self.proc.pid)
        out = self._x(["xwininfo", "-root", "-children"]).stdout or ""
        n = 0
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith("0x"):
                continue
            wid = line.split()[0]
            pid_out = self._x(["xprop", "-id", wid, "_NET_WM_PID"]).stdout or ""
            if "=" in pid_out:
                try:
                    if int(pid_out.split("=")[1].strip()) in pids:
                        self.tag_window(wid, self.appid)
                        n += 1
                except ValueError:
                    pass
        return n

    # ----- lifecycle -----
    def started(self, entry: dict, proc: subprocess.Popen) -> None:
        self.entry, self.proc, self.appid, self.in_game = entry, proc, appid_for(entry), True
        self.set_focus([self.appid, SHELL_APPID])
        if self._watch and self.available() and entry.get("source") != "steam":
            threading.Thread(target=self.watch_windows, args=(proc,), daemon=True).start()

    def watch_windows(self, proc, tries: int = 90, sleep: Callable[[float], None] = time.sleep) -> bool:
        """New windows carry no STEAM_GAME tag, so gamescope keeps showing the shell and the app
        looks like it never opened. Tag them as they appear (slow apps take 10-30 s), then focus."""
        for _ in range(tries):
            if self.proc is not proc or not self.in_game:
                return False
            if self.tag_game_windows():
                self.set_focus([self.appid, SHELL_APPID])
                return True
            sleep(1.0)
        return False

    def running(self) -> dict | None:
        if self.proc is None:
            return None
        # Launchers (steam://, heroic://) exit right away; the game then lives under them,
        # so a finished launcher process alone doesn't end the session for those sources.
        if self.proc.poll() is not None and self.entry.get("source") not in ("steam", "heroic", "lutris"):
            self._clear()
            return None
        return self.entry

    def back_to_home(self) -> None:
        """'Back to Faction': show the shell on top; the game keeps running (audio continues)."""
        self.in_game = False
        self.set_focus([SHELL_APPID] + ([self.appid] if self.appid else []))

    def resume(self) -> None:
        if self.running():
            self.in_game = True
            self.tag_game_windows()
            self.set_focus([self.appid, SHELL_APPID])

    def quit(self, grace_s: float = 5.0) -> None:
        """'Quit game': SIGTERM the process group, SIGKILL after grace period; Steam games via steam."""
        if not self.entry:
            return
        if self.entry.get("source") == "steam" and self.entry.get("steam_appid"):
            # Steam owns the game process; ask Steam to stop it, then fall back to killing by tree
            self._run(["pkill", "-TERM", "-f", f"AppId={self.entry['steam_appid']}"])
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            end = time.monotonic() + grace_s
            while self.proc.poll() is None and time.monotonic() < end:
                time.sleep(0.1)
            if self.proc.poll() is None:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        self._clear()

    def _clear(self) -> None:
        self.entry = self.proc = self.appid = None
        self.in_game = False
        self.set_focus([SHELL_APPID])

    def overlay_actions(self) -> list[dict]:
        """What the in-game Guide overlay shows. Deliberately no 'Desktop' or window 'Close'."""
        if not self.running():
            return []
        return [{"id": "home", "label": "Back to Faction"},
                {"id": "quit", "label": f"Quit {self.entry.get('title', 'game')}"}]


_session: Session | None = None


def session() -> Session:
    global _session
    if _session is None:
        _session = Session()
    return _session
