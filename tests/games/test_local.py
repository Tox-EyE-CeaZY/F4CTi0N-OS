import os
from pathlib import Path

import pytest

from faction.common import paths
from faction.games import launcher, library, local


def mk(p: Path, size: int = 10, exe: bool = False):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    if exe:
        p.chmod(0o755)
    return p


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA", tmp_path / "data")
    return tmp_path


def test_picks_game_exe_over_installers_and_helpers(home):
    g = home / "Games" / "Hollow Knight"
    mk(g / "unins000.exe", 5000)
    mk(g / "UnityCrashHandler64.exe", 9000)
    mk(g / "_CommonRedist/vcredist_x64.exe", 99999)
    mk(g / "hollow_knight.exe", 100)
    mk(g / "Other.exe", 500)
    kind, prog = local.pick(g)
    assert kind == "windows" and prog.name == "hollow_knight.exe"


def test_unreal_root_stub_beats_shipping(home):
    g = home / "Games" / "Stray"
    mk(g / "Stray.exe", 100)
    mk(g / "Hk_project/Binaries/Win64/Stray-Win64-Shipping.exe", 9999)
    assert local.pick(g)[1].name == "Stray.exe"


def test_installer_only_folder_not_listed(home):
    mk(home / "Games/Something/setup.exe", 100)
    mk(home / "Games/Something/setup-1.bin", 100)
    assert local.scan(home) == []


def test_native_preferred_and_scan_entry(home):
    g = home / "Games" / "Celeste"
    mk(g / "Celeste.x86_64", 100, exe=True)
    mk(g / "Celeste.exe", 100)
    [e] = local.scan(home)
    assert e["id"] == "local:celeste" and e["title"] == "Celeste" and e["local_kind"] == "native"
    argv = launcher.base_argv(e)
    assert argv[:3] == ["env", "-C", str(g)] and argv[3].endswith("Celeste.x86_64")


def test_windows_launch_uses_umu_with_own_prefix(home, monkeypatch):
    mk(home / "Games/Hades/Hades.exe", 100)
    [e] = local.scan(home)
    monkeypatch.setattr(local.shutil, "which", lambda n: "/usr/bin/umu-run" if n == "umu-run" else None)
    argv = launcher.base_argv(e)
    assert "/usr/bin/umu-run" in argv and argv[-1].endswith("Hades.exe")
    pfx = [a for a in argv if a.startswith("WINEPREFIX=")][0].split("=", 1)[1]
    assert Path(pfx).is_dir() and Path(pfx).name == "hades"


def test_windows_without_umu_is_a_clear_error(home, monkeypatch):
    mk(home / "Games/Hades/Hades.exe", 100)
    [e] = local.scan(home)
    monkeypatch.setattr(local.shutil, "which", lambda n: None)
    with pytest.raises(launcher.LaunchError, match="umu"):
        launcher.base_argv(e)


def test_override_file(home):
    g = home / "Games" / "Weird"
    mk(g / "bin/real.exe", 1)
    mk(g / "Weird.exe", 999)
    (g / "faction-game.json").write_text('{"title": "Weird Game", "exec": "bin/real.exe", "args": ["-w"]}')
    [e] = local.scan(home)
    assert e["title"] == "Weird Game" and e["local_program"].endswith("bin/real.exe") and e["local_args"] == ["-w"]


def test_in_library(home, monkeypatch):
    mk(home / "Games/Hades/Hades.exe", 100)
    monkeypatch.setattr(library, "SCANNERS", {"local": local.scan})
    ids = [g["id"] for g in library.scan(home)]
    assert ids == ["local:hades"]
