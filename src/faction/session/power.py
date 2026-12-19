"""org.faction.Power (system bus, faction-system): Mac "power on after power loss" toggle.

The flag file /etc/faction/power-restore enables faction-power-restore.service at boot; toggling
also applies/reverts the chipset bit immediately. Also usable as a CLI (via pkexec):
    faction-power-restore on|off|status
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from dbus_fast.service import ServiceInterface, method

FLAG = Path("/etc/faction/power-restore")
HELPER = "/usr/libexec/faction/power-restore"


def is_apple() -> bool:
    try:
        return "apple" in Path("/sys/class/dmi/id/sys_vendor").read_text().lower()
    except OSError:
        return False


def set_restore(on: bool) -> bool:
    """Create/remove the flag and apply it now. Returns the resulting state."""
    if on and not is_apple():
        return False
    FLAG.parent.mkdir(parents=True, exist_ok=True)
    if on:
        FLAG.touch()
    else:
        FLAG.unlink(missing_ok=True)
    subprocess.run([HELPER, "apply" if on else "revert"], check=False)
    return FLAG.exists()


class PowerInterface(ServiceInterface):
    def __init__(self):
        super().__init__("org.faction.Power")

    @method()
    def SetPowerRestore(self, on: "b") -> "b":
        return set_restore(on)

    @method()
    def PowerRestore(self) -> "b":
        return FLAG.exists()


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd in ("on", "off"):
        state = set_restore(cmd == "on")
        print("on" if state else "off")
        return 0 if state == (cmd == "on") else 1
    print("on" if FLAG.exists() else "off")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
