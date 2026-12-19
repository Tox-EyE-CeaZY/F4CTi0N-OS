import pytest

from faction.remote.github import normalize_install_url as n

R = "https://github.com/alice/tubeviewer"


@pytest.mark.parametrize("raw", [
    "alice/tubeviewer", " alice/tubeviewer ", "github.com/alice/tubeviewer",
    "https://github.com/alice/tubeviewer", "https://github.com/alice/tubeviewer.git",
    "https://www.github.com/alice/tubeviewer/releases", "https://github.com/alice/tubeviewer/tree/main/src",
    "faction://install?src=https%3A%2F%2Fgithub.com%2Falice%2Ftubeviewer", "faction://install?src=alice/tubeviewer",
])
def test_repo_forms(raw):
    assert n(raw) == R


def test_release_asset_kept():
    u = "https://github.com/alice/tubeviewer/releases/download/v1.2/tube.faction"
    assert n(u) == u


def test_other_https_package():
    assert n("https://example.org/apps/x.zip") == "https://example.org/apps/x.zip"


@pytest.mark.parametrize("raw", [
    "", "http://github.com/alice/x", "https://github.com/alice", "https://example.org/page",
    "javascript:alert(1)", "file:///etc/passwd", "faction://install", "alice/../x", "a" * 3000,
    "https://github.com/-bad/x",
])
def test_rejected(raw):
    with pytest.raises(ValueError):
        n(raw)
