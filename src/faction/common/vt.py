"""Linux virtual terminals: which one is showing, which one is the TV, and switching between them.

The TV (greetd: greeter, shell, Steam, desktop) runs on the VT set in /etc/greetd/config.toml
(vt = 1). Text consoles are tty2..tty6 (logind autovt gettys), the Claude Code Remote Control
console is tty8. Reading is open to everyone; switching (VT_ACTIVATE on /dev/tty0) needs root,
so only faction-system calls activate().
"""
from __future__ import annotations

import fcntl
import os
import re
from pathlib import Path

ACTIVE_FILE = Path(os.environ.get("FACTION_VT_ACTIVE", "/sys/class/tty/tty0/active"))
GREETD_CONFIG = Path(os.environ.get("FACTION_GREETD_CONFIG", "/etc/greetd/config.toml"))
CONSOLE = "/dev/tty0"
TERMINALS = (2, 3, 4, 5, 6)
CLAUDE_VT = 8
VT_ACTIVATE, VT_WAITACTIVE = 0x5606, 0x5607


def active() -> int | None:
    """Number of the VT on screen now (tty3 -> 3), or None if unknown."""
    try:
        m = re.fullmatch(r"tty(\d+)", ACTIVE_FILE.read_text().strip())
    except OSError:
        return None
    return int(m.group(1)) if m else None


def graphical() -> int:
    """The TV's VT: greetd's [terminal] vt, 1 if unset or unreadable."""
    try:
        text = GREETD_CONFIG.read_text()
    except OSError:
        return 1
    section = ""
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("["):
            section = line.strip("[] ")
        elif section == "terminal":
            m = re.fullmatch(r"vt\s*=\s*(\d+)", line)
            if m:
                return int(m.group(1))
    return 1


def on_text_vt() -> bool:
    """True when a text console (not the TV) is on screen."""
    a = active()
    return a is not None and a != graphical()


def activate(n: int, wait: bool = True) -> None:
    """Switch the screen to VT n (like chvt). Root only. Raises OSError."""
    if not 1 <= n <= 63:
        raise ValueError(f"no such VT: {n}")
    fd = os.open(CONSOLE, os.O_RDWR | os.O_NOCTTY)
    try:
        fcntl.ioctl(fd, VT_ACTIVATE, n)
        if wait:
            fcntl.ioctl(fd, VT_WAITACTIVE, n)
    finally:
        os.close(fd)
