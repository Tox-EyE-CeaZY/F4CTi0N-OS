"""Launch installed apps with the right runtime, input profile and environment."""
from __future__ import annotations

import os
import signal
from pathlib import Path

from faction.common import paths, settings
from . import registry, storage, system

REMOTE_API = "ws://127.0.0.1:7381/api"
BROWSER_CANDIDATES = ("chromium-browser", "chromium", "google-chrome-stable", "google-chrome")
BROWSER_EXTENSION = Path(os.environ.get("FACTION_BROWSER_EXT", str(paths.SYSTEM_SHARE / "browser/extension")))
WAYDROID_LAUNCH = os.environ.get("FACTION_WAYDROID_LAUNCH", "/usr/libexec/faction/waydroid-launch")


class LaunchError(RuntimeError):
    pass


def _pid_file(app_id: str) -> Path:
    return paths.RUNTIME / "apps" / f"{app_id}.pid"


def is_running(app_id: str) -> bool:
    try:
        pid = int(_pid_file(app_id).read_text())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return app_id in system.running_apps()


def stop(app_id: str) -> bool:
    try:
        pid = int(_pid_file(app_id).read_text())
        os.killpg(pid, signal.SIGTERM)
        return True
    except (OSError, ValueError):
        return False


def browser() -> str:
    cmd = settings.load().get("browser.command")
    if cmd and system.runner.which(cmd):
        return cmd
    for c in BROWSER_CANDIDATES:
        if system.runner.which(c):
            return c
    raise LaunchError("no Chromium browser found")


def command_for(e: dict) -> tuple[list[str], str | None]:
    t, app_dir = e["type"], e.get("path")
    if t == "web":
        entry = e["entry"]
        url = entry if entry.startswith(("https://", "http://")) else Path(app_dir, entry).as_uri()
        if e.get("kind") == "website" and system.runner.which("faction-browser"):
            return ["faction-browser", "--app", url], None
        # Profile = Linux user, so the default Chromium profile (~/.config/chromium) keeps each
        # profile's sign-ins separate (docs/USERS.md §6). Never pass a shared --user-data-dir.
        cmd = [browser(), f"--app={url}", "--start-fullscreen",
               "--no-first-run", "--no-default-browser-check", "--ozone-platform-hint=auto",
               f"--class=faction-{e['id']}"]
        if e.get("user_agent"):
            cmd.append(f"--user-agent={e['user_agent']}")
        if BROWSER_EXTENSION.is_dir():
            cmd.append(f"--load-extension={BROWSER_EXTENSION}")
        return cmd, app_dir
    if t == "native":
        exe = Path(app_dir, e["entry"]).resolve()
        if Path(app_dir).resolve() not in exe.parents:
            raise LaunchError("entry points outside the app directory")
        return [str(exe)], app_dir
    if t == "flatpak":
        return ["flatpak", "run", e.get("flatpak_ref") or e["entry"]], None
    if t == "android":
        # waydroid-launch sets up/starts the container and gives Waydroid a Wayland display (cage)
        # under the TV session's gamescope; bare `waydroid app launch` had neither and quit.
        pkg = e.get("android_package") or e["entry"]
        if system.runner.which(WAYDROID_LAUNCH):
            return [WAYDROID_LAUNCH, "app", "launch", pkg], None
        return ["waydroid", "app", "launch", pkg], None
    raise LaunchError(f"unknown app type {t}")


def environment(e: dict) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        FACTION_APP_ID=e["id"],
        FACTION_APP_DIR=e.get("path") or "",
        FACTION_APP_DATA=str(storage.app_data_dir(e["id"])),
        FACTION_REMOTE_API=REMOTE_API,
        FACTION_INPUT_PROFILE=(e.get("input") or ["dpad"])[0],
        FACTION_TIER=system.tier(),
    )
    return env


def launch(app_id: str, wait: bool = False) -> int:
    e = registry.get(app_id)
    if e is None:
        raise LaunchError(f"{app_id} is not installed")
    cmd, cwd = command_for(e)
    system.set_input_profile((e.get("input") or ["dpad"])[0])
    proc = system.runner.spawn(cmd, environment(e), cwd)
    pf = _pid_file(app_id)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(str(proc.pid))
    if wait:
        try:
            return proc.wait()
        finally:
            pf.unlink(missing_ok=True)
    return proc.pid
