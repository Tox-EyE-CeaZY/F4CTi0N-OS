"""org.faction.Console (system bus, faction-system, root): text consoles and Claude Code Remote Control.

The remote's Input menu (shell ModeSwitcher) offers:
  Terminal       ShowTerminal(n) -> s       switch to tty n (2..6; logind's autovt getty)
  Claude Code    StartClaudeRemote() -> s   run `claude remote-control` on tty8 as the caller
and from any text console the Input button comes back: inputd reports Action "console_return"
(instead of mode_switch) while a text VT is on screen, and this service switches to the TV's VT.
ReturnToTV() -> s does the same on request. Methods reply "" on success or a short error message.

The caller's identity comes from the bus (GetConnectionUnixUser), never from an argument, and
only a F4CTi0N profile (a card in /var/lib/faction/profiles) may start Claude: a profile can't
open a console session as another profile. Switching VTs needs CAP_SYS_TTY_CONFIG, hence root.
"""
from __future__ import annotations

import asyncio
import logging
import os
import pwd
import subprocess
from typing import Callable

from faction.common import paths, vt

log = logging.getLogger(__name__)

IFACE = "org.faction.Console"
PATH = "/org/faction/Console"
CLAUDE_UNIT = "faction-claude-rc.service"
CLAUDE_HELPER = os.environ.get("FACTION_CLAUDE_RC", "/usr/libexec/faction/claude-rc")


def profile_user(uid: int, profiles=None) -> str | None:
    """Login name for uid if it's a F4CTi0N profile, else None."""
    profiles = profiles or paths.PROFILES
    try:
        name = pwd.getpwuid(uid).pw_name
    except KeyError:
        return None
    return name if uid >= 1000 and (profiles / f"{name}.json").exists() else None


def unit_active(run=subprocess.run) -> bool:
    r = run(["systemctl", "is-active", "--quiet", CLAUDE_UNIT], check=False)
    return r.returncode == 0


def claude_command(user: str, tty: int = vt.CLAUDE_VT) -> list[str]:
    """A transient service on tty<n>, as the profile user, so the CLI gets a real terminal
    (it asks y/n questions on first use and shows its QR code there)."""
    dev = f"/dev/tty{tty}"
    return ["systemd-run", f"--unit={CLAUDE_UNIT}", "--collect", "--quiet",
            f"--uid={user}", "--service-type=simple",
            "-p", f"TTYPath={dev}", "-p", "StandardInput=tty-force", "-p", "StandardOutput=tty",
            "-p", "StandardError=tty", "-p", "TTYReset=yes", "-p", "TTYVHangup=yes",
            "-p", "WorkingDirectory=~", "--setenv=TERM=linux",
            "--description=Claude Code Remote Control (F4CTi0N)", CLAUDE_HELPER]


class Console:
    """The logic, with switching and process launching injectable for tests."""

    def __init__(self, activate: Callable[[int], None] = vt.activate, run=subprocess.run,
                 active_unit: Callable[[], bool] | None = None, chown=os.chown):
        self.activate, self.run, self.chown = activate, run, chown
        self.active_unit = active_unit or (lambda: unit_active(self.run))

    def _switch(self, n: int) -> str:
        try:
            self.activate(n)
            return ""
        except (OSError, ValueError) as e:
            log.warning("VT switch to %s failed: %s", n, e)
            return f"Couldn't switch to console {n}: {e}"

    def show_terminal(self, n: int) -> str:
        if n not in vt.TERMINALS:
            return f"No terminal {n} (use {vt.TERMINALS[0]}-{vt.TERMINALS[-1]})"
        return self._switch(n)

    def return_to_tv(self) -> str:
        return self._switch(vt.graphical())

    def on_input_action(self, action: str) -> None:
        if action == "console_return" and vt.on_text_vt():
            self.return_to_tv()

    def start_claude(self, uid: int) -> str:
        user = profile_user(uid)
        if not user:
            return "Only a F4CTi0N profile can start Claude Code"
        if not self.active_unit():
            try:            # the CLI opens /dev/tty itself; let the profile own the console it runs on
                self.chown(f"/dev/tty{vt.CLAUDE_VT}", uid, -1)
            except OSError as e:
                log.debug("chown tty%s: %s", vt.CLAUDE_VT, e)
            r = self.run(claude_command(user), capture_output=True, text=True, check=False)
            if r.returncode != 0:
                err = (r.stderr or "").strip().splitlines()
                log.warning("starting %s failed: %s", CLAUDE_UNIT, err)
                return "Couldn't start Claude Code" + (f": {err[-1]}" if err else "")
        return self._switch(vt.CLAUDE_VT)

    def stop_claude(self) -> str:
        self.run(["systemctl", "stop", CLAUDE_UNIT], check=False)
        return self.return_to_tv()


class ConsoleService:
    """org.faction.Console on the system bus. A raw message handler rather than a
    ServiceInterface, because StartClaudeRemote needs the caller's connection to know who asked."""

    def __init__(self, console: Console | None = None):
        self.console = console or Console()
        self.bus = None

    async def serve(self, bus) -> None:
        from dbus_fast import Message
        self.bus = bus
        bus.add_message_handler(self._handler)
        await bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                               interface="org.freedesktop.DBus", member="AddMatch", signature="s",
                               body=["type='signal',interface='org.faction.Input',member='Action'"]))
        await bus.request_name(IFACE)

    def _handler(self, msg):            # dbus-fast >= 5: exactly one parameter
        from dbus_fast import MessageType
        if msg.message_type == MessageType.SIGNAL:
            if msg.interface == "org.faction.Input" and msg.member == "Action" and msg.body:
                asyncio.get_running_loop().run_in_executor(None, self.console.on_input_action, msg.body[0])
            return None
        if msg.message_type != MessageType.METHOD_CALL or msg.path != PATH or msg.interface != IFACE:
            return None
        asyncio.get_running_loop().create_task(self._dispatch(msg))
        return True

    async def _caller_uid(self, sender: str) -> int:
        from dbus_fast import Message
        r = await self.bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                        interface="org.freedesktop.DBus", member="GetConnectionUnixUser",
                                        signature="s", body=[sender]))
        return int(r.body[0])

    async def _dispatch(self, msg) -> None:
        from dbus_fast import Message
        loop = asyncio.get_running_loop()
        c, m = self.console, msg.member
        try:
            if m == "ShowTerminal" and msg.signature == "i":
                res = await loop.run_in_executor(None, c.show_terminal, int(msg.body[0]))
            elif m == "ReturnToTV":
                res = await loop.run_in_executor(None, c.return_to_tv)
            elif m == "StartClaudeRemote":
                uid = await self._caller_uid(msg.sender)
                res = await loop.run_in_executor(None, c.start_claude, uid)
            elif m == "StopClaudeRemote":
                res = await loop.run_in_executor(None, c.stop_claude)
            elif m == "ClaudeRemoteRunning":
                running = await loop.run_in_executor(None, c.active_unit)
                self.bus.send(Message.new_method_return(msg, "b", [bool(running)]))
                return
            else:
                self.bus.send(Message.new_error(msg, "org.freedesktop.DBus.Error.UnknownMethod", m))
                return
            self.bus.send(Message.new_method_return(msg, "s", [res]))
        except Exception as e:          # always answer the caller
            log.exception("Console.%s", m)
            self.bus.send(Message.new_error(msg, "org.faction.Console.Error", str(e)))
