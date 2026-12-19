"""Desktop-mode environment choice (org.faction.Desktop, in faction-system).

KDE Plasma is the default and recommended (best match for gamescope/Steam; ships in the
main image). GNOME ships as a full image variant; switching = `bootc switch` + reboot, so
both stay fully updatable. Other desktops are layered with rpm-ostree ("advanced": slower
updates, can conflict with base packages).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from dbus_fast.service import ServiceInterface, method

from faction.common import paths

CHOICE = paths.SYSTEM_CONFIG / "desktop"
# id: (name, how, image-variant suffix or rpm-ostree packages, session command)
DESKTOPS = {
    "kde":      ("KDE Plasma", "image", "", "startplasma-wayland"),
    "gnome":    ("GNOME", "image", "-gnome", "gnome-session"),
    "xfce":     ("Xfce", "layer", "@xfce-desktop-environment", "startxfce4"),
    "cinnamon": ("Cinnamon", "layer", "@cinnamon-desktop-environment", "cinnamon-session"),
    "budgie":   ("Budgie", "layer", "@budgie-desktop-environment", "budgie-desktop"),
}
DEFAULT = "kde"


def current() -> str:
    try:
        v = CHOICE.read_text().strip()
        return v if v in DESKTOPS else DEFAULT
    except OSError:
        return DEFAULT


def options() -> list[dict]:
    cur = current()
    return [{"id": k, "name": n, "method": how, "recommended": k == "kde",
             "note": "Best with gamescope and Steam" if k == "kde" else
                     ("Full image variant" if how == "image" else
                      "Advanced: added on top of the system; updates take longer"),
             "current": k == cur} for k, (n, how, _, _) in DESKTOPS.items()]


def booted_image() -> str | None:
    r = subprocess.run(["bootc", "status", "--format=json"], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)["status"]["booted"]["image"]["image"]["image"]
    except (ValueError, KeyError, TypeError):
        return None


def variant_ref(ref: str, suffix: str) -> str:
    """ghcr.io/o/f4cti0n-os[-gnome]:stable -> same repo with the requested suffix."""
    repo, _, tag = ref.rpartition(":") if ":" in ref.split("/")[-1] else (ref, "", "stable")
    for d in DESKTOPS.values():
        if d[1] == "image" and d[2] and repo.endswith(d[2]):
            repo = repo[: -len(d[2])]
    return f"{repo}{suffix}:{tag or 'stable'}"


def choose(desktop: str) -> dict:
    if desktop not in DESKTOPS:
        raise ValueError(desktop)
    name, how, arg, _ = DESKTOPS[desktop]
    reboot = False
    if how == "image":
        ref = booted_image()
        if ref:
            target = variant_ref(ref, arg)
            if target != ref:
                subprocess.run(["bootc", "switch", target], check=True)
                reboot = True
    else:
        subprocess.run(["rpm-ostree", "install", "--idempotent", "--allow-inactive", arg], check=True)
        reboot = True
    CHOICE.parent.mkdir(parents=True, exist_ok=True)
    CHOICE.write_text(desktop)
    return {"desktop": desktop, "name": name, "reboot_required": reboot}


def session_command() -> str:
    return DESKTOPS[current()][3]


class DesktopInterface(ServiceInterface):
    def __init__(self):
        super().__init__("org.faction.Desktop")

    @method()
    def Options(self) -> "s":
        return json.dumps({"chosen": CHOICE.exists(), "options": options()})

    @method()
    async def Choose(self, desktop: "s") -> "s":
        import asyncio
        res = await asyncio.get_running_loop().run_in_executor(None, choose, desktop)
        return json.dumps(res)


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "session-command":
        print(session_command())
    else:
        print(json.dumps(options(), indent=1))
