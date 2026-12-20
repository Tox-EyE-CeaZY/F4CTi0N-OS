"""org.faction.Console: VT switching, Claude Code Remote Control launch, caller identity."""
import asyncio
import os
import shutil
import subprocess
import types

import pytest

from faction.common import vt
from faction.session import console as con


@pytest.fixture
def vts(tmp_path, monkeypatch):
    active = tmp_path / "active"
    greetd = tmp_path / "config.toml"
    greetd.write_text('[terminal]\nvt = 1\n\n[default_session]\nuser = "faction-greeter"\n')
    monkeypatch.setattr(vt, "ACTIVE_FILE", active)
    monkeypatch.setattr(vt, "GREETD_CONFIG", greetd)
    return active, greetd


def test_vt_parsing(vts):
    active, greetd = vts
    assert vt.active() is None and not vt.on_text_vt()
    active.write_text("tty1\n")
    assert vt.active() == 1 and vt.graphical() == 1 and not vt.on_text_vt()
    active.write_text("tty3\n")
    assert vt.on_text_vt()
    greetd.write_text("[terminal]\nvt = 7  # tv\n")
    assert vt.graphical() == 7
    greetd.unlink()
    assert vt.graphical() == 1


def make(switched, runs, active_unit=False):
    def run(cmd, **k):
        runs.append(cmd)
        return types.SimpleNamespace(returncode=0, stderr="")
    return con.Console(activate=switched.append, run=run, active_unit=lambda: active_unit,
                       chown=lambda *a: None)


def test_terminal_and_return(vts):
    active, _ = vts
    sw, runs = [], []
    c = make(sw, runs)
    assert c.show_terminal(2) == ""
    assert "No terminal" in c.show_terminal(1)          # the TV's own VT isn't a "terminal"
    active.write_text("tty2")
    c.on_input_action("mode_switch")                    # only console_return switches back
    c.on_input_action("console_return")
    active.write_text("tty1")
    c.on_input_action("console_return")                 # already on the TV: nothing to do
    assert sw == [2, 1]


def test_claude_only_for_profiles(vts, tmp_path, monkeypatch):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "p1.json").write_text("{}")
    monkeypatch.setattr(con.paths, "PROFILES", profiles)
    users = {1000: "p1", 1001: "p2", 0: "root"}
    monkeypatch.setattr(con.pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_name=users[uid]))
    sw, runs = [], []
    c = make(sw, runs)
    assert "profile" in c.start_claude(1001) and "profile" in c.start_claude(0)
    assert runs == [] and sw == []
    assert c.start_claude(1000) == ""
    cmd = runs[0]
    assert cmd[0] == "systemd-run" and "--uid=p1" in cmd and "TTYPath=/dev/tty8" in cmd
    assert cmd[-1] == con.CLAUDE_HELPER and sw == [8]
    runs.clear()
    c = make(sw, runs, active_unit=True)                # already running: just show it
    assert c.start_claude(1000) == "" and runs == [] and sw[-1] == 8


def test_claude_start_failure_is_reported(vts, tmp_path, monkeypatch):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "p1.json").write_text("{}")
    monkeypatch.setattr(con.paths, "PROFILES", profiles)
    monkeypatch.setattr(con.pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_name="p1"))
    sw = []
    c = con.Console(activate=sw.append, active_unit=lambda: False, chown=lambda *a: None,
                    run=lambda cmd, **k: types.SimpleNamespace(returncode=1, stderr="Unit already exists\n"))
    assert c.start_claude(1000) == "Couldn't start Claude Code: Unit already exists" and sw == []


@pytest.mark.skipif(not shutil.which("dbus-daemon"), reason="needs dbus-daemon")
def test_service_over_dbus(vts, tmp_path, monkeypatch):
    """Over a private bus: methods reply, the caller's uid (not an argument) picks the user,
    and an Input console_return signal switches back to the TV."""
    from dbus_fast import Message, MessageType
    from dbus_fast.aio import MessageBus
    from dbus_fast.service import ServiceInterface, signal

    active, _ = vts
    active.write_text("tty8")
    me = os.getuid()
    seen = {"sw": [], "uids": []}

    class Fake(con.Console):
        def __init__(self):
            super().__init__(activate=seen["sw"].append, run=None, active_unit=lambda: True, chown=None)

        def start_claude(self, uid):
            seen["uids"].append(uid)
            return ""

    class Input(ServiceInterface):
        def __init__(self):
            super().__init__("org.faction.Input")

        @signal()
        def Action(self) -> "ss":  # noqa: F821
            return ["console_return", "dev:remote"]

    p = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                         stdout=subprocess.PIPE, text=True)
    addr = p.stdout.readline().strip()

    async def go():
        srv = await MessageBus(bus_address=addr).connect()
        await con.ConsoleService(Fake()).serve(srv)
        cli = await MessageBus(bus_address=addr).connect()

        async def call(member, sig="", body=()):
            return await cli.call(Message(destination=con.IFACE, path=con.PATH, interface=con.IFACE,
                                          member=member, signature=sig, body=list(body)))
        r = await call("ShowTerminal", "i", [3])
        assert r.message_type == MessageType.METHOD_RETURN and r.body == [""]
        r = await call("StartClaudeRemote")
        assert r.body == [""] and seen["uids"] == [me]
        r = await call("ClaudeRemoteRunning")
        assert r.body == [True]
        r = await call("Nope")
        assert r.message_type == MessageType.ERROR
        inp = await MessageBus(bus_address=addr).connect()
        iface = Input()
        inp.export("/org/faction/Input", iface)
        await inp.request_name("org.faction.Input")
        iface.Action()
        for _ in range(100):
            if seen["sw"][-1:] == [1]:
                break
            await asyncio.sleep(0.02)
        for b in (srv, cli, inp):
            b.disconnect()

    try:
        asyncio.run(go())
    finally:
        p.terminate()
        p.wait()
    assert seen["sw"] == [3, 1]
