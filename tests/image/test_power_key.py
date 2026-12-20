"""Remote Power button: a tap must not reach logind's default poweroff; the shell turns it into Sleep."""
import configparser
from pathlib import Path

FILES = Path(__file__).resolve().parents[2] / "image/files"
CONF = FILES / "usr/lib/systemd/logind.conf.d/50-faction-power-key.conf"


def _login():
    cp = configparser.ConfigParser(strict=True)
    cp.optionxform = str
    cp.read_string(CONF.read_text())
    return cp["Login"]


def test_tap_is_ignored_by_logind():
    assert _login()["HandlePowerKey"] == "ignore"


def test_long_press_still_shuts_down():
    assert _login()["HandlePowerKeyLongPress"] == "poweroff"


def test_no_other_logind_dropin_overrides_power_key():
    others = [p for p in CONF.parent.glob("*.conf") if p != CONF and p.name > CONF.name]
    for p in others:
        assert "HandlePowerKey=" not in p.read_text(), p
