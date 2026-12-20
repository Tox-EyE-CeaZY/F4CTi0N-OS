"""Repeat presses while an app starts must not start more copies (old hardware: 10-30 s)."""
from faction_shell.backend import Launches


def test_repeat_press_while_starting_is_ignored():
    t = [0.0]
    l = Launches(clock=lambda: t[0], alive=lambda pid: True)
    assert not l.busy("builtin:browser")
    l.started("builtin:browser", 123)
    t[0] = 5
    assert l.busy("builtin:browser")
    t[0] = 30
    assert not l.busy("builtin:browser")


def test_exited_app_can_be_opened_again():
    alive = {123: True}
    l = Launches(clock=lambda: 0.0, alive=lambda pid: alive.get(pid, False))
    l.started("app:x", 123)
    assert l.busy("app:x")
    alive[123] = False
    assert not l.busy("app:x")
