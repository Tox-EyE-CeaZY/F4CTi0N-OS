"""Freeze apps and games that are behind Faction, and thaw them when they come back (console style).

Xbox and PlayStation suspend a game when you go to the home screen: it stops using the processor
and graphics card, keeps its memory, and carries on from the same frame when you return. On Steam
Deck the Decky plugin SDH-PauseGames does the same with SIGSTOP/SIGCONT on the game's processes.
This module does it for everything Faction opens:

- Plain apps and games: SIGSTOP on the launch's whole process tree, SIGCONT to resume. Each pid is
  remembered with its start time, so a pid the kernel has reused is never touched.
- Flatpak apps run in their own systemd scope (app-flatpak-<id>-<n>.scope). Chrome's sandboxed
  helpers are started through the Flatpak portal, outside the launch's tree, so those scopes are
  frozen as a whole with `systemctl --user freeze` (the cgroup freezer). systemd then also thaws
  them itself before it stops them at shutdown.
- Android (Waydroid) runs as a root LXC container, not in the TV user's tree. Waydroid's own
  container service freezes it (id.waydro.ContainerManager.Freeze on the system bus, the call
  `waydroid container freeze` makes; any user may send it). The cage window around it is left alone.

What was frozen is written to $XDG_RUNTIME_DIR/faction/frozen.json, so a shell that crashed or
restarted thaws whatever the previous one left frozen (recover()).

Which apps to freeze and when is decided by ingame.Session; this module only does the freezing.
"""
from __future__ import annotations

import json
import logging
import os
import re
import signal
import subprocess
import threading
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

FLATPAK_SCOPE_RE = re.compile(r"app-flatpak-(.+)-\d+\.scope$")
ANDROID_MARKER = "android-frozen"   # waydroid-launch's boot watchdog pauses while this file exists
WAYDROID_DBUS = ["gdbus", "call", "--system", "--dest", "id.waydro.Container", "--object-path",
                 "/ContainerManager", "--timeout", "10", "--method"]

ANDROID_APPS = os.environ.get("FACTION_ANDROID_APPS", "/usr/libexec/faction/android-apps")

Runner = Callable[[list[str]], "subprocess.CompletedProcess"]


def _spawn(argv: list[str]) -> None:
    """Fire and forget (thawing must not wait on Android)."""
    try:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        log.debug("%s: %s", argv[0], e)


def _run(argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(argv, 1, "", "")


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "faction"


class Freezer:
    def __init__(self, run: Runner = _run, signal_fn: Callable[[int, int], None] = os.kill,
                 proc_root: str = "/proc", state_dir: Path | None = None,
                 spawn: Callable[[list[str]], None] = _spawn):
        self._run = run
        self._spawn = spawn
        self._signal = signal_fn
        self._proc = proc_root
        self._dir = state_dir if state_dir is not None else runtime_dir()
        self._lock = threading.RLock()
        # app id -> {"pids": [[pid, starttime], ...], "units": [...], "android": bool}
        self.frozen: dict[str, dict] = {}

    # ----- /proc -----
    def starttime(self, pid: int) -> str | None:
        """Field 22 of /proc/<pid>/stat: identifies this process, not just its (reusable) pid."""
        try:
            with open(f"{self._proc}/{pid}/stat") as f:
                return f.read().rsplit(")", 1)[1].split()[19]
        except (OSError, IndexError):
            return None

    def flatpak_scope(self, pid: int) -> str | None:
        """The app-flatpak-*.scope unit a process lives in, if any."""
        try:
            with open(f"{self._proc}/{pid}/cgroup") as f:
                for line in f:
                    unit = line.strip().rsplit("/", 1)[-1]
                    if FLATPAK_SCOPE_RE.search(unit):
                        return unit
        except OSError:
            pass
        return None

    def flatpak_units(self, flatpak_ids: set[str]) -> list[str]:
        """Every running scope of these Flatpak apps (the portal starts helpers in scopes of their own)."""
        if not flatpak_ids:
            return []
        out = self._run(["systemctl", "--user", "list-units", "--type=scope", "--state=running",
                         "--plain", "--no-legend", "--no-pager"]).stdout or ""
        units = []
        for line in out.splitlines():
            unit = line.split()[0] if line.split() else ""
            m = FLATPAK_SCOPE_RE.search(unit)
            if m and m.group(1) in flatpak_ids:
                units.append(unit)
        return units

    # ----- freeze / thaw -----
    def is_frozen(self, app_id: str) -> bool:
        return app_id in self.frozen

    def freeze(self, app_id: str, pids: set[int], android: bool = False) -> bool:
        """Stop these processes (and the Flatpak scopes and Android container they belong to).
        Returns True if anything was frozen."""
        with self._lock:
            if app_id in self.frozen:
                return True
            pids = {p for p in pids if p > 1 and p != os.getpid()}
            scopes = {p: self.flatpak_scope(p) for p in pids}
            fids = {FLATPAK_SCOPE_RE.search(u).group(1) for u in scopes.values() if u}
            units = []
            for unit in self.flatpak_units(fids):
                if self._run(["systemctl", "--user", "freeze", unit]).returncode == 0:
                    units.append(unit)
                else:
                    log.warning("couldn't freeze %s; stopping its processes one by one", unit)
            stopped = []
            for p in sorted(pids):
                if scopes.get(p) in units:
                    continue                      # the cgroup freezer has it
                st = self.starttime(p)
                if st is None:
                    continue
                try:
                    self._signal(p, signal.SIGSTOP)
                    stopped.append([p, st])
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            frozen_android = False
            if android:
                self._mark_android(True)
                r = self._run(WAYDROID_DBUS + ["id.waydro.ContainerManager.Freeze"])
                frozen_android = r.returncode == 0
                if not frozen_android:
                    self._mark_android(False)
                    log.warning("Android didn't freeze: %s", (r.stderr or "").strip()[:200])
            if not (stopped or units or frozen_android):
                return False
            self.frozen[app_id] = {"pids": stopped, "units": units, "android": frozen_android}
            self._save()
            log.info("froze %s: %d processes, %d Flatpak scopes%s", app_id, len(stopped), len(units),
                     ", Android" if frozen_android else "")
            return True

    def thaw(self, app_id: str) -> bool:
        with self._lock:
            rec = self.frozen.pop(app_id, None)
            if rec is None:
                return False
            self._thaw(rec)
            self._save()
            log.info("thawed %s", app_id)
            return True

    def thaw_all(self) -> None:
        with self._lock:
            for app_id in list(self.frozen):
                self.thaw(app_id)

    def _thaw(self, rec: dict) -> None:
        if rec.get("android"):
            r = self._run(WAYDROID_DBUS + ["id.waydro.ContainerManager.Unfreeze"])
            if r.returncode != 0:
                log.warning("Android didn't unfreeze: %s", (r.stderr or "").strip()[:200])
            self._mark_android(False)
            if r.returncode == 0:
                self._spawn([ANDROID_APPS, "refresh"])     # else the screen can stay black
        for unit in rec.get("units", []):
            self._run(["systemctl", "--user", "thaw", unit])
        for p, st in rec.get("pids", []):
            if self.starttime(p) != st:
                continue                          # gone, or the pid now belongs to something else
            try:
                self._signal(p, signal.SIGCONT)
            except (ProcessLookupError, PermissionError, OSError):
                pass

    def unfreeze_android(self) -> None:
        """Android may have frozen itself (Waydroid's suspend_action when Android sleeps): always
        safe to ask before showing it."""
        self._run(WAYDROID_DBUS + ["id.waydro.ContainerManager.Unfreeze"])
        self._mark_android(False)

    # ----- state file (a restarted shell thaws what the old one froze) -----
    def _state_file(self) -> Path:
        return self._dir / "frozen.json"

    def _save(self) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp = self._state_file().with_suffix(".tmp")
            tmp.write_text(json.dumps(self.frozen))
            tmp.replace(self._state_file())
        except OSError as e:
            log.debug("frozen.json: %s", e)

    def _mark_android(self, on: bool) -> None:
        f = self._dir / ANDROID_MARKER
        try:
            if on:
                self._dir.mkdir(parents=True, exist_ok=True)
                f.write_text(str(os.getpid()))
            else:
                f.unlink(missing_ok=True)
        except OSError:
            pass

    def recover(self) -> int:
        """Thaw everything a previous shell left frozen. Returns how many apps that was."""
        try:
            left = json.loads(self._state_file().read_text())
        except (OSError, ValueError):
            left = {}
        n = 0
        with self._lock:
            for app_id, rec in (left.items() if isinstance(left, dict) else []):
                if app_id in self.frozen or not isinstance(rec, dict):
                    continue
                log.info("thawing %s, left frozen by an earlier Faction", app_id)
                self._thaw(rec)
                n += 1
            if n or (self._dir / ANDROID_MARKER).exists():
                self._mark_android(False)
            self._save()
        return n
