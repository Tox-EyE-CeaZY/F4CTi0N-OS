"""faction-updater: os | apps | status | check | rollback  (docs/ARCHITECTURE.md §10).

os   — root (system timer): `bootc upgrade` downloads + stages; applied on next boot.
apps — user (session timer): flatpak update + add-on updates via faction.pkg.
Defers while media is playing (MPRIS PlaybackStatus == Playing).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from faction.common import paths, settings

MAX_DEFER_S = 3 * 3600


def _run(cmd: list[str], timeout: int = 3600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def media_playing() -> bool:
    """True if any MPRIS player reports Playing (session bus via busctl, no deps)."""
    if not shutil.which("busctl"):
        return False
    r = _run(["busctl", "--user", "--json=short", "list"], timeout=10)
    try:
        names = [n["name"] for n in json.loads(r.stdout or "[]")]
    except ValueError:
        return False
    for n in names:
        if not n.startswith("org.mpris.MediaPlayer2."):
            continue
        s = _run(["busctl", "--user", "get-property", n, "/org/mpris/MediaPlayer2",
                  "org.mpris.MediaPlayer2.Player", "PlaybackStatus"], timeout=5)
        if '"Playing"' in s.stdout:
            return True
    return False


def wait_until_idle() -> None:
    start = time.monotonic()
    while media_playing() and time.monotonic() - start < MAX_DEFER_S:
        time.sleep(300)


def bootc_status() -> dict:
    r = _run(["bootc", "status", "--format=json"], timeout=60)
    try:
        st = json.loads(r.stdout)["status"]
    except (ValueError, KeyError, TypeError):
        return {}
    def ver(slot):
        s = st.get(slot) or {}
        img = (s.get("image") or {})
        return {"version": img.get("version"), "digest": img.get("imageDigest")} if img else None
    return {"booted": ver("booted"), "staged": ver("staged"), "rollback": ver("rollback")}


STAGED_CHANGELOG = paths.STATE / "staged-changelog.json"


def staged_root() -> str | None:
    """Filesystem root of the staged deployment (ostree), if any."""
    r = _run(["rpm-ostree", "status", "--json"], timeout=60)
    try:
        for d in json.loads(r.stdout)["deployments"]:
            if d.get("staged"):
                return f"/ostree/deploy/{d['osname']}/deploy/{d['checksum']}.{d['serial']}"
    except (ValueError, KeyError, TypeError):
        pass
    return None


def save_staged_changelog() -> None:
    root = staged_root()
    if not root:
        return
    src = Path(root) / "usr/share/faction/changelog.json"
    try:
        STAGED_CHANGELOG.write_text(src.read_text())
        STAGED_CHANGELOG.chmod(0o644)
    except OSError as e:
        print(f"no staged changelog: {e}", file=sys.stderr)


def stage_os() -> dict:
    """Download and stage the newest OS image (`bootc upgrade`).

    Returns {"ok": bool, "staged": slot-or-None (only when something new was staged), "error": str}.
    Shared by the timer (`faction-updater os`) and Settings > Updates > Check now.
    """
    before = bootc_status().get("staged")
    r = _run(["bootc", "upgrade", "--quiet"])
    if r.returncode != 0:
        return {"ok": False, "staged": None, "error": (r.stderr or r.stdout or "").strip()}
    after = bootc_status().get("staged")
    if after and after != before:
        save_staged_changelog()
        return {"ok": True, "staged": after, "error": ""}
    return {"ok": True, "staged": None, "error": ""}


FACTION_APP = "/usr/libexec/faction-app/faction-app"
APP_RESULT = Path("/run/faction-app/last.json")


def update_app(apply: str = "idle") -> dict:
    """Install (and apply) a newer Faction app bundle; see /usr/libexec/faction-app/faction-app.

    Returns its result: {"result": up-to-date|applied|next-boot|needs-os|unsupported|error|failed,
    "seq": int, "message": str}. Images older than app updates have no faction-app: unsupported.
    """
    if not Path(FACTION_APP).exists():
        return {"result": "unsupported", "message": ""}
    r = _run([FACTION_APP, "check", "--apply", apply], timeout=3600)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"result": "error", "message": (r.stderr or "faction-app failed").strip()[-300:]}


def update_os() -> int:
    if not settings.load().get("updates.auto", True):
        return 0
    # Faction's own code first: small download, restarts only Faction (when nothing is playing).
    app = update_app("idle")
    print(f"app: {json.dumps(app)}")
    res = stage_os()
    if not res["ok"]:
        print(res["error"], file=sys.stderr)
        return 1
    after = res["staged"]
    if after:
        print(f"staged {after}")
        # Tell the logged-in TV session (best-effort; shell shows "Update ready").
        from faction.session.accounts import active_tv_user
        user = active_tv_user()
        if user:
            _run(["busctl", f"--machine={user}@.host", "--user", "call", "org.faction.Shell",
                  "/org/faction/Shell", "org.faction.Shell", "Notify", "sss", "Update ready",
                  "Restart to finish installing the update.", "update"], timeout=10)
    return 0


def update_apps() -> int:
    if not settings.load().get("updates.auto", True):
        return 0
    wait_until_idle()
    rc = 0
    # System Flatpaks and add-ons are the package service's (it runs as root and owns the shared
    # install); this job runs in the TV user's session, so ask it over D-Bus and wait.
    try:
        from faction.pkg import client
        ok, msg = client.run_job("update_all")
        if not ok:
            print(f"app updates failed: {msg}", file=sys.stderr)
            rc |= 1
    except Exception as e:  # never let one bad add-on break the timer
        print(f"app updates failed: {e}", file=sys.stderr)
        rc |= 1
    if shutil.which("flatpak"):
        # Sideloaded apps live in the user install, which this session owns.
        rc |= _run(["flatpak", "update", "--user", "-y", "--noninteractive"]).returncode
    return rc


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "os":
        return update_os()
    if cmd == "apps":
        return update_apps()
    if cmd == "status":
        app = _run([FACTION_APP, "status"], timeout=30).stdout if Path(FACTION_APP).exists() else ""
        print(json.dumps({"os": bootc_status(), "app": json.loads(app or "null")}, indent=2))
        return 0
    if cmd == "check":
        return subprocess.call(["systemctl", "start", "--no-block", "faction-update-system.service"])
    if cmd == "rollback":
        return subprocess.call(["bootc", "rollback"])
    print(__doc__)
    return 2


