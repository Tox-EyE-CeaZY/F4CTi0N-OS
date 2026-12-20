import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
os.environ["FACTION_VT_ACTIVE"] = "/nonexistent/tty0-active"   # never the CI machine's console
os.environ.setdefault("FACTION_SHARE", str(ROOT / "image/files/usr/share/faction"))

import pytest  # noqa: E402


@pytest.fixture
def store(tmp_path):
    from faction.input.profiles import ProfileStore
    return ProfileStore(dirs=[ROOT / "image/files/usr/share/faction/remotes"], learned_dir=tmp_path / "remotes")
