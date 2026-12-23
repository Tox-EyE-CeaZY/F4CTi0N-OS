"""Thin wrappers around external tools so tests can swap them out."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

from faction.common import paths


class Runner:
    """Runs commands. Tests replace `faction.pkg.system.runner` with a fake."""

    def run(self, cmd: list[str], timeout: int = 1800) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    def stream(self, cmd: list[str], on_line, timeout: int = 1800, env: dict | None = None) -> subprocess.CompletedProcess:
        """Like run(), but calls on_line(text) for each stdout line as it arrives (progress)."""
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                text=True, errors="replace", env=env, bufsize=1)
        err: list[str] = []
        reader = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
        reader.start()
        timed_out = threading.Event()

        def expire():
            timed_out.set()
            proc.kill()
        watchdog = threading.Timer(timeout, expire)
        watchdog.daemon = True
        watchdog.start()
        out: list[str] = []
        try:
            for line in proc.stdout:
                out.append(line)
                try:
                    on_line(line.rstrip("\r\n"))
                except Exception:  # noqa: BLE001 - a progress callback must never break the install
                    pass
            proc.wait()
        finally:
            watchdog.cancel()
            reader.join(5)
        if timed_out.is_set():
            raise subprocess.TimeoutExpired(cmd, timeout)
        return subprocess.CompletedProcess(cmd, proc.returncode, "".join(out), "".join(err))

    def which(self, name: str) -> str | None:
        return shutil.which(name)

    def spawn(self, cmd: list[str], env: dict, cwd: str | None = None) -> subprocess.Popen:
        return subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                                start_new_session=True)


runner = Runner()


def tier() -> str:
    """'full' | 'lite'. Session writes $XDG_RUNTIME_DIR/faction/tier; env/etc override."""
    t = os.environ.get("FACTION_TIER")
    if t in ("full", "lite"):
        return t
    for f in (paths.RUNTIME / "tier", paths.SYSTEM_CONFIG / "tier"):
        try:
            t = f.read_text().strip()
            if t in ("full", "lite"):
                return t
        except OSError:
            pass
    return "full"


def android_available() -> tuple[bool, str]:
    if tier() != "full":
        return False, "Android apps need a GPU with Vulkan (this device runs the lite tier)"
    if not runner.which("waydroid"):
        return False, "Android support (Waydroid) is not installed"
    return True, ""


def flatpak_available() -> tuple[bool, str]:
    if not runner.which("flatpak"):
        return False, "Flatpak is not installed"
    return True, ""


FLATPAK_SCOPE = "--system"  # apps are shared by all profiles (docs/USERS.md §2)


def flatpak_apps() -> set[str]:
    r = runner.run(["flatpak", "list", FLATPAK_SCOPE, "--app", "--columns=application"], timeout=60)
    return {l.strip() for l in r.stdout.splitlines() if l.strip()} if r.returncode == 0 else set()


def waydroid_packages() -> set[str]:
    r = runner.run(["waydroid", "app", "list"], timeout=60)
    out = set()
    if r.returncode == 0:
        for line in r.stdout.splitlines():
            if line.strip().lower().startswith("packagename:"):
                out.add(line.split(":", 1)[1].strip())
    return out


def set_input_profile(profile: str) -> None:
    """Best-effort: tell faction-inputd which profile the focused app wants."""
    if not runner.which("gdbus"):
        return
    try:
        runner.run(["gdbus", "call", "--session", "--dest", "org.faction.Input",
                    "--object-path", "/org/faction/Input",
                    "--method", "org.faction.Input.SetProfile", profile], timeout=3)
    except Exception:  # noqa: BLE001 - inputd may not be running
        pass


def running_apps(apps_dir: Path | None = None) -> set[str]:
    """App ids with a live process, for any profile (scans /proc command lines)."""
    apps_dir = str(apps_dir or paths.APPS_DIR) + "/"
    found: set[str] = set()
    for pid in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().decode("utf-8", "replace").replace("\0", " ")
        except OSError:
            continue
        i = cmd.find(apps_dir)
        if i >= 0:
            found.add(cmd[i + len(apps_dir):].split("/", 1)[0].split(" ", 1)[0])
        j = cmd.find("--class=faction-")
        if j >= 0:
            found.add(cmd[j + len("--class=faction-"):].split(" ", 1)[0])
    return found
