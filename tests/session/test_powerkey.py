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


def test_keep_holding_forces_right_away():
    w = pk.HoldWatcher(clock=lambda: 0)
    w.feed("remote", 1, now=0)
    assert w.poll(now=pk.HOLD_S) == "reboot"
    assert w.next_deadline(now=pk.HOLD_S) == pk.FORCE_S - pk.HOLD_S
    assert w.poll(now=pk.FORCE_S) == "force"


def test_press_again_while_restarting_forces():
    w = pk.HoldWatcher(clock=lambda: 0)
    w.feed("remote", 1, now=0)
    assert w.poll(now=pk.HOLD_S) == "reboot"
    w.feed("remote", 0, now=pk.HOLD_S + 0.2)
    assert w.feed("remote", 1, now=pk.HOLD_S + 2) == "force"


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
