"""Per-app updates: what the Store's Updates tab, the tile glyph and the hold-OK menu read."""
import subprocess

from faction.pkg import pending, registry, sources, updates


class Rel:
    def __init__(self, version):
        self.version, self.url, self.asset_name, self.sha256, self.notes = version, "https://x/a.faction", "a.faction", "", ""


def _with_updates(runner, out, rc=0):
    real = runner.run

    def run(cmd, timeout=0):
        if cmd[:3] == ["flatpak", "remote-ls", "--system"] and "--updates" in cmd:
            runner.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, rc, out, "offline" if rc else "")
        return real(cmd, timeout)
    runner.run = run


def _addon(app_id="io.github.me.tool", version="1.0"):
    registry.put({"id": app_id, "name": "Tool", "version": version, "type": "web",
                  "update": {"type": "github", "repo": "me/tool"}})


def test_check_all_lists_flatpaks_and_addons(env, runner, monkeypatch):
    registry.put({"id": "tv.kodi.Kodi", "name": "Kodi", "version": "flatpak", "type": "flatpak"})
    _addon()
    _with_updates(runner, "tv.kodi.Kodi\t21.2\norg.freedesktop.Platform\t\nnot an id\n")
    monkeypatch.setattr(sources, "latest_for", lambda upd, gj=None: Rel("1.1"))
    st = pending.check_all()
    by = {a["id"]: a for a in st["apps"]}
    assert by["tv.kodi.Kodi"] == {**by["tv.kodi.Kodi"], "name": "Kodi", "kind": "flatpak", "latest": "21.2"}
    assert by["io.github.me.tool"]["kind"] == "addon" and by["io.github.me.tool"]["latest"] == "1.1"
    assert "org.freedesktop.Platform" in by  # a system app Faction didn't install is still listed
    assert st["checked"] > 0 and pending.load() == st


def test_unreachable_source_keeps_what_it_said_before(env, runner, monkeypatch):
    registry.put({"id": "tv.kodi.Kodi", "name": "Kodi", "version": "flatpak", "type": "flatpak"})
    _addon()
    _with_updates(runner, "tv.kodi.Kodi\t21.2\n")
    monkeypatch.setattr(sources, "latest_for", lambda upd, gj=None: Rel("1.1"))
    pending.check_all()
    _with_updates(runner, "", rc=1)

    def offline(upd, gj=None):
        raise sources.SourceError("offline")
    monkeypatch.setattr(sources, "latest_for", offline)
    assert {a["id"] for a in pending.check_all()["apps"]} == {"tv.kodi.Kodi", "io.github.me.tool"}


def test_check_one_flatpak_and_addon(env, runner, monkeypatch):
    registry.put({"id": "tv.kodi.Kodi", "name": "Kodi", "version": "flatpak", "type": "flatpak"})
    _addon()
    _with_updates(runner, "tv.kodi.Kodi\t21.2\norg.videolan.VLC\t3.1\n")
    r = pending.check_one("tv.kodi.Kodi")
    assert r["update"] and r["latest"] == "21.2"
    assert [a["id"] for a in r["pending"]["apps"]] == ["tv.kodi.Kodi"]  # VLC wasn't asked about
    monkeypatch.setattr(sources, "latest_for", lambda upd, gj=None: Rel("1.0"))
    assert pending.check_one("io.github.me.tool")["update"] is False
    registry.put({"id": "com.web.app", "name": "Web", "version": "1", "type": "web"})
    assert "doesn't say" in pending.check_one("com.web.app")["error"]
    assert "isn't installed" in pending.check_one("nope.not.here")["error"]


def test_update_one_flatpak_runs_flatpak_update_for_that_app(env, runner):
    registry.put({"id": "tv.kodi.Kodi", "name": "Kodi", "version": "flatpak", "type": "flatpak"})
    _with_updates(runner, "tv.kodi.Kodi\t21.2\n")
    pending.check_all()
    r = pending.update_one("tv.kodi.Kodi")
    assert r["ok"] and ["flatpak", "update", "--system", "-y", "--noninteractive", "tv.kodi.Kodi"] in runner.calls
    assert pending.load()["apps"] == []


def test_update_one_addon_open_app_says_close_it(env, runner, monkeypatch):
    _addon()
    monkeypatch.setattr(sources, "latest_for", lambda upd, gj=None: Rel("2.0"))
    _with_updates(runner, "")
    pending.check_all()
    monkeypatch.setattr(updates, "apply", lambda items, prog=None, **k: [{"id": items[0]["id"], "ok": False,
                                                                          "skipped": "app is running"}])
    r = pending.update_one("io.github.me.tool")
    assert not r["ok"] and "Close the app" in r["error"]
    assert [a["id"] for a in pending.load()["apps"]] == ["io.github.me.tool"]  # still waiting


def test_update_one_already_current(env, runner):
    registry.put({"id": "tv.kodi.Kodi", "name": "Kodi", "version": "flatpak", "type": "flatpak"})
    _with_updates(runner, "")
    r = pending.update_one("tv.kodi.Kodi")
    assert r["ok"] and r["uptodate"]
    assert not any(c[:2] == ["flatpak", "update"] for c in runner.calls)


def test_service_has_per_app_update_methods():
    from faction.pkg import service
    for m in ("PendingUpdates", "CheckAllUpdates", "CheckAppUpdate", "UpdateApp", "UpdatesChanged"):
        assert hasattr(service.Packages, m)
