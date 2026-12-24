import json

import pytest

from faction.common import paths
from faction.pkg import catalog, installer, registry, sources, storage, updates

from pkghelpers import WEB, make_pkg


def release(version, asset="tube.faction", digest=None):
    a = {"name": asset, "browser_download_url": f"https://github.com/alice/tube/releases/download/v{version}/{asset}"}
    if digest:
        a["digest"] = digest
    return {"tag_name": f"v{version}", "draft": False, "prerelease": False, "body": "notes", "assets": [a]}


@pytest.fixture
def gh(env, monkeypatch):
    """Fake GitHub: releases + downloads served from tmp files."""
    state = {"rel": release("1.0.0"), "files": {}, "index": {"version": 1, "addons": []}}

    def get_json(url):
        if url.endswith("/index.json"):
            return state["index"]
        assert url.endswith("/repos/alice/tube/releases/latest"), url
        return state["rel"]

    def download(url, dest, name=None, sha=None, progress=None):
        dest.mkdir(parents=True, exist_ok=True)
        out = dest / (name or url.rsplit("/", 1)[1])
        out.write_bytes(state["files"][url])
        return out

    monkeypatch.setattr(sources, "http_get_json", get_json)
    monkeypatch.setattr(sources, "download", download)

    def publish(version, manifest_extra=None, files=None):
        state["rel"] = release(version)
        p = make_pkg(env / f"tube-{version}.faction", {**WEB, "version": version, **(manifest_extra or {})},
                     files or {"index.html": version})
        state["files"][state["rel"]["assets"][0]["browser_download_url"]] = p.read_bytes()
    state["publish"] = publish
    return state


@pytest.mark.parametrize("src,kind,val", [
    ("https://github.com/alice/tube", "github", "alice/tube"),
    ("https://github.com/alice/tube/releases/tag/v1", "github", "alice/tube"),
    ("alice/tube", "github", "alice/tube"),
    ("github:alice/tube", "github", "alice/tube"),
    ("faction://install?src=https%3A%2F%2Fgithub.com%2Falice%2Ftube", "github", "alice/tube"),
    ("https://example.com/x.faction", "url", "https://example.com/x.faction"),
    ("https://github.com/alice/tube/releases/download/v1/tube.faction", "url",
     "https://github.com/alice/tube/releases/download/v1/tube.faction"),
])
def test_classify(src, kind, val):
    assert sources.classify(src) == (kind, val)


def test_github_latest_picks_asset_and_digest():
    rel = release("2.0", "tube.faction", "sha256:abc")
    rel["assets"].insert(0, {"name": "source.tar.gz", "browser_download_url": "https://x/s"})
    r = sources.github_latest("alice/tube", None, lambda u: rel)
    assert (r.version, r.asset_name, r.sha256) == ("2.0", "tube.faction", "abc")
    with pytest.raises(sources.SourceError):
        sources.github_latest("alice/tube", "*.apk", lambda u: rel)


def test_install_from_github_then_update(gh):
    gh["publish"]("1.0.0")
    info = installer.inspect("https://github.com/alice/tube")
    assert info["installable"] and info["remote"] and info["version"] == "1.0.0"
    r = installer.install("alice/tube", accept_risk=True)
    assert r.version == "1.0.0"
    assert updates.check() == []
    gh["publish"]("1.2.0")
    avail = updates.check()
    assert [a["latest"] for a in avail] == ["1.2.0"]
    res = updates.apply(avail)
    assert res == [{"id": WEB["id"], "ok": True, "version": "1.2.0"}]
    assert (paths.APPS_DIR / WEB["id"] / "index.html").read_text() == "1.2.0"
    assert updates.load_state()["available"] == []


def test_update_that_raises_risk_is_held(gh):
    gh["publish"]("1.0.0")
    installer.install("alice/tube", accept_risk=True)
    gh["publish"]("2.0.0", {"customizations": [{"type": "service", "path": "svc.sh"}]},
                  {"index.html": "x", "svc.sh": "#!/bin/sh"})
    res = updates.apply(updates.check())
    assert res[0]["ok"] is False and res[0]["needs_review"]["risk"] == "high"
    assert registry.get(WEB["id"])["version"] == "1.0.0"


def test_if_due_respects_interval(gh):
    gh["publish"]("1.0.0")
    installer.install("alice/tube", accept_risk=True)
    updates.check()
    gh["publish"]("1.1.0")
    assert updates.check(if_due=True) == []  # checked moments ago
    assert updates.check(if_due=False)


def test_official_catalog_skips_confirmation(gh, monkeypatch):
    gh["index"] = {"version": 1, "addons": [{"id": WEB["id"], "repo": "alice/tube", "name": "Tube", "version": "1.0.0"}]}
    catalog.refresh()
    gh["publish"]("1.0.0")
    r = installer.install("store:" + WEB["id"])  # official + low risk: no accept needed
    assert registry.get(r.id)["official"] is True
    entries = catalog.entries()
    assert entries[0]["installed_version"] == "1.0.0" and entries[0]["official"]


def test_official_id_from_other_repo_is_not_official(gh):
    gh["index"] = {"version": 1, "addons": [{"id": WEB["id"], "repo": "bob/real", "name": "Tube"}]}
    catalog.refresh()
    gh["publish"]("1.0.0")
    with pytest.raises(installer.NeedsConfirmation):
        installer.install("alice/tube")


def test_catalog_keeps_last_good_copy(gh, monkeypatch):
    gh["index"] = {"version": 1, "addons": [{"id": WEB["id"], "repo": "alice/tube", "name": "Tube"}]}
    catalog.refresh()

    def boom(url):
        raise sources.SourceError("offline")
    monkeypatch.setattr(sources, "http_get_json", boom)
    c = catalog.refresh()
    assert c["errors"] and c["indexes"][0]["addons"][0]["id"] == WEB["id"]


def test_download_checksum(env, monkeypatch, tmp_path):
    import io
    import urllib.request

    class R(io.BytesIO):
        headers = {"Content-Length": "5"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: R(b"hello"))
    with pytest.raises(sources.SourceError, match="checksum"):
        sources.download("https://x/a.faction", tmp_path, sha256="00")
    import hashlib
    ok = sources.download("https://x/a.faction", tmp_path, sha256=hashlib.sha256(b"hello").hexdigest())
    assert ok.read_bytes() == b"hello"
    with pytest.raises(sources.SourceError, match="https"):
        sources.download("http://x/a.faction", tmp_path)


def test_tag_prefix_picks_newest_release_of_that_addon():
    # One repo (the OS repo) publishes several add-ons: equalizer-v1.2.0, other-v9.0.0, ...
    rels = [release("9.0.0"), release("1.10.0"), release("1.2.0"), release("2.0.0")]
    rels[0]["tag_name"] = "other-v9.0.0"
    rels[1]["tag_name"] = "equalizer-v1.10.0"
    rels[2]["tag_name"] = "equalizer-v1.2.0"
    rels[3]["tag_name"], rels[3]["prerelease"] = "equalizer-v2.0.0", True
    seen = []

    def get_json(url):
        seen.append(url)
        return rels
    r = sources.github_latest("acme/os", "*.faction", get_json, tag_prefix="equalizer-v")
    assert seen == ["https://api.github.com/repos/acme/os/releases?per_page=100"]
    assert r.version == "1.10.0" and r.origin == {"type": "github", "repo": "acme/os", "asset": "*.faction",
                                                   "tag_prefix": "equalizer-v"}
    with pytest.raises(sources.SourceError):
        sources.github_latest("acme/os", None, get_json, tag_prefix="missing-v")


def test_store_install_and_update_from_a_shared_repo(env, monkeypatch):
    """An official add-on kept in the OS repo: store:<id> resolves through its tag prefix."""
    state = {"rels": [], "files": {}}
    index = {"version": 1, "addons": [{"id": WEB["id"], "repo": "acme/os", "name": "Tube",
                                       "tag_prefix": "tube-v", "asset": "*.faction"}]}

    def get_json(url):
        if url.endswith("/index.json"):
            return index
        assert url.endswith("/repos/acme/os/releases?per_page=100"), url
        return state["rels"]

    def download(url, dest, name=None, sha=None, progress=None):
        dest.mkdir(parents=True, exist_ok=True)
        out = dest / (name or url.rsplit("/", 1)[1])
        out.write_bytes(state["files"][url])
        return out

    def publish(version):
        upd = {"type": "github", "repo": "acme/os", "asset": "*.faction", "tag_prefix": "tube-v"}
        p = make_pkg(env / f"tube-{version}.faction", {**WEB, "version": version, "update": upd},
                     {"index.html": version})
        rel = release(version)
        rel["tag_name"] = f"tube-v{version}"
        state["rels"].insert(0, rel)
        state["files"][rel["assets"][0]["browser_download_url"]] = p.read_bytes()

    monkeypatch.setattr(sources, "http_get_json", get_json)
    monkeypatch.setattr(sources, "download", download)
    other = release("5.0.0")
    other["tag_name"] = "v5.0.0"            # the OS's own release must not be picked
    state["rels"].append(other)
    catalog.refresh()
    publish("1.0.0")
    r = installer.install("store:" + WEB["id"])
    assert r.version == "1.0.0" and registry.get(WEB["id"])["official"] is True
    publish("1.1.0")
    avail = updates.check()
    assert [a["latest"] for a in avail] == ["1.1.0"]
    assert updates.apply(avail)[0]["ok"]
    assert (paths.APPS_DIR / WEB["id"] / "index.html").read_text() == "1.1.0"
