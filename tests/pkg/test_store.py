"""Software center backend: Flathub browse/search/install (system-wide Flatpak)."""
import subprocess

import pytest

from faction.pkg import installer, registry, store

LS = ("tv.kodi.Kodi\tKodi\tOpen source home theater\t21.0\n"
      "org.videolan.VLC\tVLC\tMultimedia player\t3.0\n"
      "org.example.Kodiak\tKodiak Notes\tTake notes\t1.0\n"
      "garbage line without tabs\n"
      "org.gnome.Calculator\tCalculator\tDo sums, kodi free\t45\n")


@pytest.fixture(autouse=True)
def synced(runner, monkeypatch):
    base = runner.run

    def run(cmd, timeout=0):
        if cmd[:2] == ["flatpak", "remote-ls"]:
            runner.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, LS, "")
        return base(cmd, timeout)
    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(store, "_flatpak_roots", lambda: [])


def test_parse_skips_junk():
    assert [a["id"] for a in store.remote_apps()] == [
        "tv.kodi.Kodi", "org.videolan.VLC", "org.example.Kodiak", "org.gnome.Calculator"]


def test_featured_uses_live_data_and_hides_missing(env):
    f = store.featured()
    assert [a["id"] for a in f] == ["tv.kodi.Kodi", "org.videolan.VLC"]   # curated apps absent from Flathub drop out
    assert f[0]["summary"] == "Open source home theater" and f[0]["installed"] is False


def test_featured_falls_back_when_remote_not_synced(env, runner, monkeypatch):
    monkeypatch.setattr(store, "remote_apps", lambda: [])
    ids = [a["id"] for a in store.featured()]
    assert "tv.kodi.Kodi" in ids and "com.github.iwalton3.jellyfin-media-player" in ids


def test_search_ranks_name_before_summary(env):
    ids = [a["id"] for a in store.search("kodi")]
    assert ids == ["tv.kodi.Kodi", "org.example.Kodiak", "org.gnome.Calculator"]
    assert store.search("zzzz") == []
    assert [a["id"] for a in store.search("")] == ["tv.kodi.Kodi", "org.videolan.VLC"]


def test_install_registers_app_system_wide(env, runner):
    steps = []
    r = store.install("tv.kodi.Kodi", lambda p, m: steps.append(p))
    assert r == {"id": "tv.kodi.Kodi", "name": "Kodi"}
    cmd = [c for c in runner.calls if c[:2] == ["flatpak", "install"]][0]
    assert "--system" in cmd and cmd[-2:] == ["flathub", "tv.kodi.Kodi"]
    assert any(c[:2] == ["flatpak", "remote-add"] for c in runner.calls)
    e = registry.get("tv.kodi.Kodi")
    assert (e["type"], e["flatpak_ref"], e["name"]) == ("flatpak", "tv.kodi.Kodi", "Kodi")
    assert steps[-1] == 100
    assert store.search("kodi")[0]["installed"] is True
    assert installer.remove("tv.kodi.Kodi")
    assert ["flatpak", "uninstall", "--system", "-y", "--noninteractive", "tv.kodi.Kodi"] in runner.calls


@pytest.mark.parametrize("bad", ["", "kodi", "../../x", "a.b", "tv.kodi.Kodi; rm -rf /", "-y.evil.App"])
def test_install_rejects_bad_ids(env, runner, bad):
    with pytest.raises(installer.InstallError):
        store.install(bad)
    assert not [c for c in runner.calls if c[:2] == ["flatpak", "install"]]


def test_install_failure_reports_flatpak_error(env, runner, monkeypatch):
    base = runner.run

    def run(cmd, timeout=0):
        if cmd[:2] == ["flatpak", "install"]:
            return subprocess.CompletedProcess(cmd, 1, "", "error: no space left")
        return base(cmd, timeout)
    monkeypatch.setattr(runner, "run", run)
    with pytest.raises(installer.InstallError, match="no space left"):
        store.install("tv.kodi.Kodi")
    assert registry.get("tv.kodi.Kodi") is None


def test_sources_add_and_remove(env, runner, monkeypatch):
    from faction.pkg import catalog
    monkeypatch.setattr(catalog, "refresh", lambda *a, **k: {"indexes": []})
    r = store.add_source("https://example.org/repo/fancy.flatpakrepo")
    assert r["name"] == "example.org"
    assert ["flatpak", "remote-add", "--system", "--if-not-exists", "example.org",
            "https://example.org/repo/fancy.flatpakrepo"] in runner.calls
    store.add_source("https://example.org/index.json")
    assert "https://example.org/index.json" in [s["url"] for s in store.sources() if s["kind"] == "addons"]
    assert catalog.OFFICIAL_INDEX in catalog.index_urls()
    assert store.remove_source("addons", "https://example.org/index.json")
    assert "https://example.org/index.json" not in catalog.index_urls()
    for bad in ("http://example.org/x.flatpakrepo", "https://u:p@example.org/x.flatpakrepo",
                "https://example.org/readme.txt", "file:///etc/passwd"):
        with pytest.raises(installer.InstallError):
            store.add_source(bad)
    with pytest.raises(installer.InstallError):
        store.remove_source("flatpak", "flathub")
    with pytest.raises(installer.InstallError):
        store.remove_source("addons", catalog.OFFICIAL_INDEX)


def test_install_uses_the_apps_own_repository(env, runner, monkeypatch):
    monkeypatch.setattr(store, "remote_apps", lambda: [{"id": "org.x.App", "name": "X", "summary": "", "remote": "other"}])
    store.install("org.x.App")
    assert [c for c in runner.calls if c[:2] == ["flatpak", "install"]][0][-2:] == ["other", "org.x.App"]
