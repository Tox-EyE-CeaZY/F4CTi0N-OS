"""Static checks for the installer ISO configs (image/iso/*.toml).

The auto ISO runs Anaconda in cmdline mode (`text --non-interactive`): any mandatory spoke left
incomplete aborts the install, and there is no keyboard on the target to fix it. These tests pin
the directives that keep it unattended.
"""
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

ISO = Path(__file__).resolve().parents[2] / "image/iso"
USERS = "org.fedoraproject.Anaconda.Modules.Users"
VARIANTS = ["auto", "interactive"]


def load(variant):
    return tomllib.loads((ISO / f"{variant}.toml").read_text())


def kickstart(variant):
    return load(variant)["customizations"]["installer"]["kickstart"]["contents"]


def commands(ks):
    """Top-level kickstart commands (outside %pre/%post/%packages sections)."""
    out, in_section = [], False
    for line in ks.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("%end"):
            in_section = False
        elif re.match(r"%(pre|post|packages|onerror|traceback)\b", line):
            in_section = True
        elif not in_section:
            out.append(line.split()[0])
    return out


def section(ks, name):
    m = re.search(rf"^%{name}\b[^\n]*\n(.*?)^%end", ks, re.S | re.M)
    assert m, f"missing %{name}"
    return m.group(1)


@pytest.mark.parametrize("variant", VARIANTS)
def test_users_module_disabled(variant):
    # Without this, "Root password" and "User creation" are mandatory spokes.
    assert USERS in load(variant)["customizations"]["installer"]["modules"]["disable"]


@pytest.mark.parametrize("variant", VARIANTS)
def test_no_user_commands(variant):
    # rootpw/user/sshkey are handled by the Users module, which is disabled.
    assert not {"rootpw", "user", "sshkey", "group"} & set(commands(kickstart(variant)))


@pytest.mark.parametrize("variant", VARIANTS)
def test_sections_closed(variant):
    ks = kickstart(variant)
    opens = len(re.findall(r"^%(pre|post|packages|onerror|traceback)\b", ks, re.M))
    assert opens == len(re.findall(r"^%end\s*$", ks, re.M))


@pytest.mark.parametrize("variant", VARIANTS)
def test_switches_to_published_image(variant):
    post = section(kickstart(variant), "post")
    assert "bootc switch --mutate-in-place --transport registry ghcr.io/@OWNER@/@IMAGE@:stable" in post


def test_auto_is_unattended():
    cmds = commands(kickstart("auto"))
    for needed in ("text", "zerombr", "autopart", "reboot", "%include"):
        assert needed in cmds, needed
    assert "text --non-interactive" in kickstart("auto")


def test_auto_include_written_by_pre():
    ks = kickstart("auto")
    inc = re.search(r"^%include\s+(\S+)", ks, re.M).group(1)
    pre = section(ks, "pre")
    assert f"> {inc}" in pre and f">> {inc}" in pre
    assert "clearpart" in pre and "ignoredisk --only-use" in pre


def test_auto_pre_is_valid_bash():
    pre = section(kickstart("auto"), "pre")
    subprocess.run(["bash", "-n"], input=pre, text=True, check=True)


def test_auto_warns_before_slow_deployment():
    m = re.search(r"^%pre-install\b[^\n]*\n(.*?)^%end", kickstart("auto"), re.S | re.M)
    assert m, "missing %pre-install"
    assert "/dev/tty1" in m.group(1) and "20-40+ minutes" in m.group(1)
    subprocess.run(["bash", "-n"], input=m.group(1), text=True, check=True)
