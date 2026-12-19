import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "mkcl", Path(__file__).resolve().parents[2] / "image/scripts/make-changelog.py")
mkcl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mkcl)

MD = """# Changelog
## Unreleased
- new: Profiles
- fixed: Remote lag
- Plain line
## 0.0.1
- old
"""

def test_unreleased():
    items = mkcl.unreleased(MD)
    assert items == [{"type": "new", "text": "Profiles"}, {"type": "fixed", "text": "Remote lag"},
                     {"type": "new", "text": "Plain line"}]

def test_commit_types():
    assert mkcl.commit_type("fix: crash on eject") == ("fixed", "crash on eject")
    assert mkcl.commit_type("Add Jellyfin rows")[0] == "new"
    assert mkcl.SKIP.search("ci: bump")
    assert not mkcl.SKIP.search("Integrate phone remote")

def test_history_kept_and_capped():
    prev = [{"version": str(i), "items": []} for i in range(60)]
    out = mkcl.build("v2", MD, None, prev)
    assert out[0]["version"] == "v2" and len(out) == 50
