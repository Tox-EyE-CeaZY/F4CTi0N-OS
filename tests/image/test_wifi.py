"""2015 MacBook Pro (BCM43602): brcmfmac must not stay blacklisted by broadcom-wl's config."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIGURE = (ROOT / "image/scripts/configure.sh").read_text()


def _unblacklist_block() -> str:
    start = CONFIGURE.index("for f in /usr/lib/modprobe.d/*.conf")
    end = CONFIGURE.index("# Silent boot")
    return CONFIGURE[start:end]


def test_brcmfmac_unblacklisted(tmp_path):
    lib, etc = tmp_path / "lib", tmp_path / "etc"
    lib.mkdir(), etc.mkdir()
    (lib / "broadcom-wl-blacklist.conf").write_text(
        "blacklist b43\nblacklist brcmfmac\nblacklist brcmsmac\n  blacklist brcmfmac   \n")
    (etc / "default-disable-broadcom-wl.conf").write_text("blacklist wl")
    block = _unblacklist_block().replace("/usr/lib/modprobe.d", str(lib)).replace("/etc/modprobe.d", str(etc))
    subprocess.run(["bash", "-euo", "pipefail", "-c", block], check=True, capture_output=True)
    text = (lib / "broadcom-wl-blacklist.conf").read_text()
    assert not re.search(r"blacklist\s+brcmfmac", text)
    assert "blacklist brcmsmac" in text and "blacklist b43" in text
    assert (etc / "default-disable-broadcom-wl.conf").read_text() == "blacklist wl"


def test_firmware_package():
    assert "brcmfmac-firmware" in (ROOT / "image/scripts/packages.sh").read_text()
