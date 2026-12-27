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
APP_LOCK = Path("/var/lib/faction-app/lock")      # faction-app holds it while it works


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


def app_status() -> dict:
    """faction-app's state: {"image": {...}, "linked", "good", "trying", "next", "bad"}."""
    if not Path(FACTION_APP).exists():
        return {}
    r = _run([FACTION_APP, "status"], timeout=30)
    try:
        st = json.loads(r.stdout or "{}")
    except ValueError:
        return {}
    return st if isinstance(st, dict) else {}


def _proc_cmdlines():
    for d in Path("/proc").glob("[0-9]*"):
        try:
            yield d, (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue


def shell_user() -> str | None:
    """User of the running TV shell (the greeter's when nobody is signed in)."""
    import pwd
    users = []
    for d, cmd in _proc_cmdlines():
        if len(cmd) >= 3 and cmd[0].endswith(b"python3") and b"faction_shell" in cmd[1:3]:
            try:
                users.append(pwd.getpwuid(d.stat().st_uid).pw_name)
            except (OSError, KeyError):
                pass
    return next((u for u in users if u != "faction-greeter"), users[0] if users else None)


def _user_bus(user: str, *args: str, timeout: int = 15):
    """busctl on the TV user's session bus. Not busctl's machine option for user@.host: from here
    (a root system service) that fails with "Failed to start transient service unit ... Transport
    endpoint is not connected", so every update looked busy and only installed at a restart.
    Run busctl as the user, on their bus socket."""
    import os
    import pwd
    try:
        pw = pwd.getpwnam(user)
    except KeyError:
        return subprocess.CompletedProcess([], 1, "", f"no user {user}")
    rt = f"/run/user/{pw.pw_uid}"
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "XDG_RUNTIME_DIR": rt,
           "DBUS_SESSION_BUS_ADDRESS": f"unix:path={rt}/bus"}
    cmd = ["busctl", "--user", *args]
    if os.getuid() != pw.pw_uid:
        cmd = ["setpriv", f"--reuid={pw.pw_uid}", f"--regid={pw.pw_gid}", "--init-groups", *cmd]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def app_locked() -> bool:
    """faction-app is running (a check, download or install holds its lock)."""
    import fcntl
    try:
        with open(APP_LOCK, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def flatpak_busy() -> bool:
    return any(cmd and cmd[0].endswith(b"flatpak") and any(
        a in (b"install", b"update", b"uninstall") for a in cmd[1:4]) for _d, cmd in _proc_cmdlines())


def apply_now(seq: int) -> tuple[str, str]:
    """Install the waiting app update now, without our own idle check (the user pressed Install
    now). Runs as its own unit: applying restarts Faction, the caller included. Returns
    (faction-app's result, last line of its log) once it ends without restarting the caller."""
    r = _run(["systemd-run", "--unit=faction-app-apply", "--collect", "--wait", "--pipe", "--quiet",
              "--description=Install the waiting F4CTi0N app update", FACTION_APP, "apply", str(seq)],
             timeout=1800)
    err = [l.strip() for l in (r.stderr or "").splitlines() if l.strip()]
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1]).get("result", "error")
    except (ValueError, IndexError, AttributeError):
        res = "error"
    return res, (err[-1] if err else "")


def idle_blocker() -> str:
    """Why restarting Faction for an update would interrupt someone now ("" = it wouldn't):
    an app or picture-in-picture on screen, something playing, an app install running."""
    if flatpak_busy():
        return "An app is installing"
    user = shell_user()
    if not user:
        return ""
    r = _user_bus(user, "call", "org.faction.Shell", "/org/faction/Shell", "org.faction.Shell",
                  "ReloadBlocker")
    if r.returncode == 0 and r.stdout.startswith("s "):
        why = json.loads(r.stdout[2:].strip() or '""')
        if why:
            return why
    else:                    # a shell from before ReloadBlocker
        r = _user_bus(user, "call", "org.faction.Shell", "/org/faction/Shell", "org.faction.Shell",
                      "CanReload")
        if r.returncode or r.stdout.strip() != "b true":
            return "Faction is busy" if r.returncode == 0 else "Faction isn't answering"
    if user == "faction-greeter":
        return ""
    r = _user_bus(user, "--json=short", "list", timeout=10)
    try:
        names = [n["name"] for n in json.loads(r.stdout or "[]")]
    except (ValueError, KeyError, TypeError):
        return "Faction isn't answering"
    for n in names:
        if n.startswith("org.mpris.MediaPlayer2."):
            p = _user_bus(user, "get-property", n, "/org/mpris/MediaPlayer2",
                          "org.mpris.MediaPlayer2.Player", "PlaybackStatus", timeout=5)
            if '"Playing"' in p.stdout:
                who = n.removeprefix("org.mpris.MediaPlayer2.").split(".")[0]
                return f"Something is playing ({who})"
    return ""


def tv_idle() -> bool:
    return not idle_blocker()


def apply_pending(detach: bool = False) -> str:
    """Install a downloaded app update that is waiting ("next") if the TV is idle.

    Returns "none" (nothing waiting), "busy" (try again later) or "started"/faction-app's result.
    detach: run it as its own unit, for callers that restarting Faction would kill.
    """
    seq = app_status().get("next")
    if not isinstance(seq, int):
        return "none"
    if not tv_idle():
        return "busy"
    cmd = [FACTION_APP, "apply", str(seq)]
    if detach:
        r = _run(["systemd-run", "--unit=faction-app-apply", "--collect", "--no-block",
                  "--description=Install the waiting F4CTi0N app update", *cmd], timeout=30)
        return "started" if r.returncode == 0 else "error"
    r = _run(cmd, timeout=1800)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1]).get("result", "error")
    except (ValueError, IndexError, AttributeError):
        return "error"


def update_os() -> int:
    if not settings.load().get("updates.auto", True):
        return 0
    # Faction's own code first: small download, restarts only Faction (when nothing is playing).
    app = update_app("idle")
    print(f"app: {json.dumps(app)}")
    # Downloaded earlier but Faction was busy then: install it now if the TV is idle.
    # (faction-update-system is never restarted by an app update, so no need to detach.)
    pending = apply_pending()
    if pending != "none":
        print(f"app pending: {pending}")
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
            _user_bus(user, "call", "org.faction.Shell", "/org/faction/Shell", "org.faction.Shell",
                      "Notify", "sss", "Update ready", "Restart to finish installing the update.",
                      "update", timeout=10)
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


