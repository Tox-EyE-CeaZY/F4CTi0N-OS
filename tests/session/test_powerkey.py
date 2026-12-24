"""faction-powerkeyd: hold Power to restart; forced through the kernel when the system is stuck."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from faction import powerkey as pk  # noqa: E402


def test_tap_does_nothing():
    w = pk.HoldWatcher(clock=lambda: 0)
    assert w.feed("remote", 1, now=0) is None
    assert w.poll(now=0.5) is None
    assert w.feed("remote", 0, now=0.6) is None
    assert w.poll(now=60) is None


def test_hold_restarts_then_forces_if_still_up():
    w = pk.HoldWatcher(clock=lambda: 0)
    w.feed("remote", 1, now=0)
    assert w.poll(now=pk.HOLD_S - 0.1) is None
    assert w.poll(now=pk.HOLD_S) == "reboot"
    assert w.poll(now=pk.HOLD_S + 0.5) is None           # once
    w.feed("remote", 0, now=pk.HOLD_S + 1)
    assert w.poll(now=pk.HOLD_S + pk.GRACE_S - 1) is None
    assert w.poll(now=pk.HOLD_S + pk.GRACE_S) == "force"  # shutdown hung: kernel restart
    assert w.poll(now=pk.HOLD_S + pk.GRACE_S + 5) is None


def test_keep_holding_forces_only_after_a_long_hold():
    w = pk.HoldWatcher(clock=lambda: 0)
    w.feed("remote", 1, now=0)
    assert w.poll(now=pk.HOLD_S) == "reboot"
    assert w.next_deadline(now=pk.HOLD_S) == pk.FORCE_S - pk.HOLD_S
    assert w.poll(now=10) is None                     # still holding while it restarts: fine
    assert w.poll(now=pk.FORCE_S) == "force"
    assert pk.FORCE_S >= 15


def test_remote_vanishing_mid_hold_does_not_force():
    # The Bluetooth remote (or inputd's uinput device) disappears during the clean shutdown, so
    # its release never arrives. That used to look like an 8 s hold and forced a sysrq restart,
    # which leaves the MacBook's Bluetooth chip hung.
    w = pk.HoldWatcher(clock=lambda: 0)
    w.feed("remote", 1, now=0)
    assert w.poll(now=pk.HOLD_S) == "reboot"
    w.lost("remote")
    assert w.poll(now=pk.FORCE_S + 1) is None
    assert w.poll(now=pk.HOLD_S + pk.GRACE_S) == "force"   # only a really stuck shutdown


def test_tap_while_restarting_does_not_force_but_second_hold_does():
    w = pk.HoldWatcher(clock=lambda: 0)
    w.feed("remote", 1, now=0)
    assert w.poll(now=pk.HOLD_S) == "reboot"
    w.feed("remote", 0, now=pk.HOLD_S + 0.2)
    assert w.feed("remote", 1, now=pk.HOLD_S + 2) is None
    w.feed("remote", 0, now=pk.HOLD_S + 2.3)
    assert w.poll(now=pk.HOLD_S + 3) is None
    w.feed("remote", 1, now=pk.HOLD_S + 4)
    assert w.poll(now=pk.HOLD_S + 4 + pk.HOLD_S) == "force"


def test_force_closes_bluetooth_first(tmp_path):
    drv = tmp_path / "btusb"
    (drv / "1-3:1.2").mkdir(parents=True)
    (drv / "unbind").write_text("")
    sysrq = tmp_path / "sysrq"
    sysrq.write_text("")
    pk.force_reboot(sysrq=str(sysrq), sleep=lambda _s: None, btusb=str(drv))
    assert (drv / "unbind").read_text() == "1-3:1.2"


def test_acpi_button_triple_press():
    """ACPI power buttons send press+release together, so they can't be held."""
    w = pk.HoldWatcher(clock=lambda: 0)
    for i, t in enumerate((0, 0.8, 1.6)):
        w.feed("acpi", 1, now=t)
        r = w.feed("acpi", 0, now=t)
        assert r == ("reboot" if i == 2 else None)


def test_slow_taps_on_acpi_dont_add_up():
    w = pk.HoldWatcher(clock=lambda: 0)
    for t in (0, 2, 4, 6):
        w.feed("acpi", 1, now=t)
        assert w.feed("acpi", 0, now=t) is None


def test_force_reboot_uses_sysrq(tmp_path):
    f = tmp_path / "sysrq"
    f.write_text("")
    writes = []

    class Spy:
        def __init__(self, *_a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def write(self, k): writes.append(k)
    import builtins
    real = builtins.open
    builtins.open = lambda p, *a, **k: Spy() if p == str(f) else real(p, *a, **k)
    try:
        pk.force_reboot(sysrq=str(f), sleep=lambda _s: None)
    finally:
        builtins.open = real
    assert writes == ["s", "u", "b"]


def test_ir_remote_fifo_hold_and_lost(tmp_path):
    w = pk.HoldWatcher(clock=lambda: 0)
    assert pk.feed_remote(w, b"1", now=0) == [None]
    assert w.poll(now=pk.HOLD_S) == "reboot"                     # held through faction-tvird
    w2 = pk.HoldWatcher(clock=lambda: 0)
    pk.feed_remote(w2, b"1", now=0)
    pk.feed_remote(w2, b"L", now=1)                              # link dropped mid-press: not held
    assert w2.poll(now=pk.FORCE_S + 1) is None
    w3 = pk.HoldWatcher(clock=lambda: 0)
    for t in (0, 0.5, 1.0):                                      # quick presses arrive batched (BLE)
        assert pk.feed_remote(w3, b"10", now=t) == [None, None]
    assert w3.poll(now=2) is None                                # never counted as ACPI triple taps


def test_remote_fifo_created_readable(tmp_path):
    import os
    import stat
    path = str(tmp_path / "pk" / "remote")
    fd = pk.open_remote_fifo(path, group="nonexistent-group-xyz")
    assert fd is not None and stat.S_ISFIFO(os.stat(path).st_mode)
    wfd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    os.write(wfd, b"1")
    os.close(wfd)
    assert os.read(fd, 16) == b"1"
    os.close(fd)
