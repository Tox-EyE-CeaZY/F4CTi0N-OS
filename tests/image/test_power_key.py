"""Remote Power button: a tap must not reach logind's default poweroff; the shell turns it into Sleep.
Holding Power restarts the machine, even when everything else has crashed."""
import configparser
from pathlib import Path

FILES = Path(__file__).resolve().parents[2] / "image/files"
CONF = FILES / "usr/lib/systemd/logind.conf.d/50-faction-power-key.conf"
UNIT = FILES / "usr/lib/systemd/system/faction-powerkeyd.service"


def _ini(path, section):
    cp = configparser.ConfigParser(strict=True)
    cp.optionxform = str
    cp.read_string(path.read_text())
    return cp[section]


def _login():
    return _ini(CONF, "Login")


def test_tap_is_ignored_by_logind():
    assert _login()["HandlePowerKey"] == "ignore"


def test_long_press_restarts():
    assert _login()["HandlePowerKeyLongPress"] == "reboot"


def test_no_other_logind_dropin_overrides_power_key():
    others = [p for p in CONF.parent.glob("*.conf") if p != CONF and p.name > CONF.name]
    for p in others:
        assert "HandlePowerKey=" not in p.read_text(), p


def test_powerkeyd_survives_a_wedged_system():
    unit, svc = _ini(UNIT, "Unit"), _ini(UNIT, "Service")
    assert unit["DefaultDependencies"] == "no"           # not stopped early in a hanging shutdown
    assert svc["Restart"] == "always" and svc["OOMScoreAdjust"] == "-1000"
    assert _ini(UNIT, "Install")["WantedBy"] == "sysinit.target"
    configure = (FILES.parent / "scripts/configure.sh").read_text()
    assert "faction-powerkeyd.service" in configure
    wrapper = FILES / "usr/bin/faction-powerkeyd"
    assert "faction.powerkey" in wrapper.read_text()


def test_kernel_level_fallbacks():
    sysctl = (FILES / "usr/lib/sysctl.d/60-faction-recovery.conf").read_text()
    assert "kernel.panic = 10" in sysctl
    wd = _ini(FILES / "usr/lib/systemd/system.conf.d/60-faction-watchdog.conf", "Manager")
    assert wd["RuntimeWatchdogSec"] and wd["RebootWatchdogSec"]
