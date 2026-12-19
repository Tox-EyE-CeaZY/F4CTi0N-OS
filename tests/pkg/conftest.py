import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "src", ROOT / "sdk"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from faction.common import paths  # noqa: E402
from faction.pkg import system  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pkghelpers import FakeRunner  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated filesystem: shared state, profile home, runtime."""
    state, home = tmp_path / "var-lib-faction", tmp_path / "home"
    state.mkdir()
    for name, val in {
        "STATE": state, "APPS_DIR": state / "apps", "APPS_DB": state / "apps.json",
        "CONFIG": home / ".config/faction", "DATA": home / ".local/share/faction",
        "APP_DATA": home / ".local/share/faction/appdata", "RUNTIME": tmp_path / "run/faction",
        "SETTINGS": home / ".config/faction/settings.json", "SYSTEM_CONFIG": tmp_path / "etc-faction",
        "DOWNLOADS": home / "Downloads",
    }.items():
        monkeypatch.setattr(paths, name, val)
    monkeypatch.setenv("FACTION_TIER", "full")
    return tmp_path


@pytest.fixture
def runner(monkeypatch):
    r = FakeRunner()
    monkeypatch.setattr(system, "runner", r)
    return r


