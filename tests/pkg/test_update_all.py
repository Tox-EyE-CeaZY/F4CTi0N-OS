"""Automatic app updates: the updater timer must call things that exist (v.245 crashed on a
missing faction.pkg.updates.update_all) and system Flatpaks go through org.faction.Packages."""
import ast
import inspect
import sys
import types

from faction.pkg import client, service, updates
from faction.updater import core


def test_update_all_updates_system_flatpaks_and_addons(env, runner, monkeypatch):
    monkeypatch.setattr(updates, "check", lambda *a, **k: [{"id": "x"}])
    monkeypatch.setattr(updates, "apply", lambda items, prog=None, **k: [{"id": i["id"], "ok": True} for i in items])
    out = updates.update_all()
    assert ["flatpak", "update", "--system", "-y", "--noninteractive"] in runner.calls
    assert out["flatpak"] == 0 and out["addons"] == [{"id": "x", "ok": True}]


def test_update_all_without_flatpak_still_updates_addons(env, runner, monkeypatch):
    runner.tools.discard("flatpak")
    monkeypatch.setattr(updates, "check", lambda *a, **k: [])
    assert updates.update_all()["flatpak"] is None
    assert not any(c[0] == "flatpak" for c in runner.calls)


def test_service_updateall_runs_update_all():
    assert "updates.update_all" in inspect.getsource(service.Packages.UpdateAll)


def test_updater_calls_only_existing_pkg_functions():
    """Every faction.pkg `updates.X` / `client.X` the updater and CLI reference must exist."""
    for mod, name in ((core, "updates"), (core, "client")):
        tree = ast.parse(inspect.getsource(mod))
        target = {"updates": updates, "client": client}[name]
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == name:
                assert hasattr(target, n.attr), f"{name}.{n.attr} does not exist"


def test_update_apps_goes_through_package_service(monkeypatch):
    monkeypatch.setattr(core.settings, "load", lambda: {})
    monkeypatch.setattr(core, "wait_until_idle", lambda: None)
    monkeypatch.setattr(core.shutil, "which", lambda n: "/usr/bin/flatpak")
    calls = []
    monkeypatch.setattr(core, "_run", lambda cmd, timeout=0: calls.append(cmd) or types.SimpleNamespace(returncode=0))
    jobs = []
    monkeypatch.setattr(client, "run_job", lambda m, arg=None, progress=None: jobs.append(m) or (True, "{}"))
    assert core.update_apps() == 0
    assert jobs == ["update_all"]
    assert calls == [["flatpak", "update", "--user", "-y", "--noninteractive"]]


def test_update_apps_reports_service_failure(monkeypatch):
    monkeypatch.setattr(core.settings, "load", lambda: {})
    monkeypatch.setattr(core, "wait_until_idle", lambda: None)
    monkeypatch.setattr(core.shutil, "which", lambda n: None)
    def boom(*a, **k):
        raise client.ServiceError("package service unavailable")
    monkeypatch.setattr(client, "run_job", boom)
    assert core.update_apps() == 1
