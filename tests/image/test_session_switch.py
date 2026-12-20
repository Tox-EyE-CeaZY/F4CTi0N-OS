"""One-shot Desktop switch: never survives a reboot, never sticks (faction-session)."""
import os

import pytest
import stat
import subprocess
from pathlib import Path

FILES = Path(__file__).resolve().parents[2] / "image/files"
SESSION = FILES / "usr/bin/faction-session"


def _run(tmp_path, flag_text, writable=True, args=()):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for name in ("faction-session-tv", "faction-session-desktop"):
        f = bindir / name
        f.write_text(f"#!/bin/sh\necho {name.rsplit('-', 1)[1]}\n")
        f.chmod(0o755)
    flag = tmp_path / "next-session"
    flag.write_text(flag_text)
    if not writable:
        flag.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    env = dict(os.environ, FACTION_NEXT_SESSION=str(flag), FACTION_SESSION_DIR=str(bindir))
    out = subprocess.run(["bash", str(SESSION), *args], env=env, capture_output=True, text=True)
    flag.chmod(0o644)
    return out, flag.read_text()


def test_desktop_once_then_tv(tmp_path):
    out, left = _run(tmp_path, "desktop\n")
    assert out.stdout.strip() == "desktop" and left == ""


def test_empty_flag_is_tv(tmp_path):
    out, _ = _run(tmp_path, "")
    assert out.stdout.strip() == "tv"


def test_uncleared_flag_does_not_stick(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root ignores the read-only bit")
    out, left = _run(tmp_path, "desktop\n", writable=False)
    assert out.stdout.strip() == "tv" and left == "desktop\n"


def test_next_sets_flag_without_starting_a_session(tmp_path):
    out, left = _run(tmp_path, "", args=("--next", "desktop"))
    assert out.returncode == 0 and out.stdout == "" and left == "desktop\n"


def test_flag_cleared_every_boot():
    line = next(l for l in (FILES / "usr/lib/tmpfiles.d/faction.conf").read_text().splitlines()
                if "next-session" in l and not l.startswith("#"))
    assert line.split()[0] == "F"   # F truncates at boot; f would keep a stale "desktop"
