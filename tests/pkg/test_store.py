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


def test_kodi_repair_without_another_download(env, runner):
    runner.flatpaks.add("tv.kodi.Kodi")
    assert not store.featured()[0]["installed"]
    runner.calls.clear()
    store.install("tv.kodi.Kodi")
    assert registry.get("tv.kodi.Kodi")["entry"] == "tv.kodi.Kodi"
    assert all(c[1] == "list" for c in runner.calls)


def test_kodi_setup_failure_is_reported(env, runner, monkeypatch):
    base = runner.run

    def fail(cmd, timeout=0):
        if cmd[1] == "remote-add":
            return subprocess.CompletedProcess(cmd, 1, "", "network unavailable")
        return base(cmd, timeout)

    monkeypatch.setattr(runner, "run", fail)
    with pytest.raises(installer.InstallError, match="Flathub: network unavailable"):
        store.install("tv.kodi.Kodi")
    assert not registry.load() and not runner.flatpaks


def test_kodi_existing_remote_and_late_icon(env, runner, monkeypatch):
    monkeypatch.setattr(store, "_configured_remotes", lambda: [{"name": "flathub"}])
    monkeypatch.setattr(store, "_flatpak_roots", lambda: [env])
    store.install("tv.kodi.Kodi")
    assert not any(c[1] in ("remote-add", "remote-ls") for c in runner.calls)
    assert not registry.listing()[0]["icon"]
    icon = env / "app/tv.kodi.Kodi/current/active/files/share/icons/hicolor/512x512/apps/tv.kodi.Kodi.png"
    icon.parent.mkdir(parents=True)
    icon.touch()
    assert registry.listing()[0]["icon"] == str(icon)
    assert store.featured()[0]["icon"] == str(icon)


def test_kodi_no_false_success(env, runner, monkeypatch):
    monkeypatch.setattr(store.system, "flatpak_apps", lambda: set())
    with pytest.raises(installer.InstallError, match="did not deploy"):
        store.install("tv.kodi.Kodi")
    assert not registry.load()


def test_kodi_store_job_over_dbus(env, runner, monkeypatch):
    import asyncio
    import json
    import shutil
    from faction.common import bus
    from faction.pkg.service import Packages

    if not shutil.which("dbus-daemon"):
        pytest.skip("dbus-daemon unavailable")
    icon = env / "exports/share/icons/hicolor/scalable/apps/tv.kodi.Kodi.svg"
    icon.parent.mkdir(parents=True)
    icon.touch()
    monkeypatch.setattr(store, "_flatpak_roots", lambda: [env])

    async def check():
        service = Packages(asyncio.get_running_loop())
        server = await bus.serve("Packages", service)
        client = await bus.connect("Packages")
        try:
            proxy = await bus.proxy(client, "Packages")
            finished = asyncio.Queue()
            proxy.on_job_finished(lambda job, ok, msg: finished.put_nowait((job, ok, msg)))
            app = json.loads(await proxy.call_store_browse(""))[0]
            job = await proxy.call_store_install(app["id"], app["name"])
            result, ok, message = await asyncio.wait_for(finished.get(), 5)
            assert result == job and ok, message
            installed = json.loads(await proxy.call_list())[0]
            assert installed["id"] == "tv.kodi.Kodi" and installed["icon"] == str(icon)
        finally:
            service.pool.shutdown()
            client.disconnect()
            server.disconnect()

    with subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                          stdout=subprocess.PIPE, text=True) as daemon:
        try:
            monkeypatch.setenv("DBUS_SYSTEM_BUS_ADDRESS", daemon.stdout.readline().strip())
            asyncio.run(check())
        finally:
            daemon.terminate()


def test_store_preserves_permission_error():
    result = subprocess.CompletedProcess([], 1, "", "warning: Operation not permitted\n" +
                                         "error: Cannot deploy Kodi\n" + "x" * 250)
    message = str(store._flatpak_error("Kodi", result))
    assert message.startswith("Kodi: error: Cannot deploy Kodi")
    assert "Operation not permitted" in message


def test_saved_website_uses_faction_browser(env, runner):
    from faction.pkg import launch

    runner.tools.add("faction-browser")
    url = "https://example.org/watch"
    saved = installer.install_website(url, "Example")
    entry = registry.get(saved["id"])
    assert launch.command_for(entry) == (["faction-browser", "--app", url], None)
    assert installer.install_website(url + "#watch", "Example")["id"] == saved["id"]
    with pytest.raises(installer.InstallError):
        installer.install_website("file:///etc/passwd", "Local file")


def test_install_reports_download_progress(env, runner):
    steps = []
    store.install("tv.kodi.Kodi", lambda p, m: steps.append((p, m)))
    percents = [p for p, _ in steps]
    assert percents == sorted(percents) and percents[-1] == 100
    assert (store.PROGRESS_START + (store.PROGRESS_END - store.PROGRESS_START) // 4,
            "Downloading 1 of 2 · 1.2 MB/s") in steps
    assert any(m == "Downloading 2 of 2" for _, m in steps)


def test_progress_parser_handles_single_operation():
    seen = []
    p = store._FlatpakProgress(lambda pct, msg: seen.append((pct, msg)))
    for line in ("Looking for matches…", "1. [✓] org.kde.Platform", "Installing…",
                 "Installing… ███  50%  800.2 kB/s  00:01", "Installing… ███  50%  800.2 kB/s  00:01"):
        p(line)
    assert seen == [(store.PROGRESS_START, "Downloading"),
                    (store.PROGRESS_START + (store.PROGRESS_END - store.PROGRESS_START) // 2, "Downloading · 800.2 kB/s")]


def test_install_retries_a_dropped_download(env, runner, monkeypatch):
    base, tries, steps = runner.run, [], []

    def run(cmd, timeout=0):
        if cmd[:2] == ["flatpak", "install"]:
            tries.append(cmd)
            if len(tries) == 1:
                runner.calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 1, "", "error: While pulling runtime: Timeout was reached")
        return base(cmd, timeout)
    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(store.time, "sleep", lambda s: None)
    assert store.install("tv.kodi.Kodi", lambda p, m: steps.append(m))["id"] == "tv.kodi.Kodi"
    assert len(tries) == 2 and registry.get("tv.kodi.Kodi")
    assert any("Retrying (2 of 3)" in m for m in steps)


def test_install_gives_up_after_three_tries(env, runner, monkeypatch):
    tries = []

    def run(cmd, timeout=0):
        if cmd[:2] == ["flatpak", "install"]:
            tries.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, "", "error: Could not connect: Network is unreachable")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(runner, "run", run)
    monkeypatch.setattr(store.time, "sleep", lambda s: None)
    with pytest.raises(installer.InstallError, match="Network is unreachable"):
        store.install("tv.kodi.Kodi")
    assert len(tries) == store.INSTALL_ATTEMPTS


def test_install_does_not_retry_a_full_disk(env, runner, monkeypatch):
    tries = []

    def run(cmd, timeout=0):
        if cmd[:2] == ["flatpak", "install"]:
            tries.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, "", "error: No space left on device")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(runner, "run", run)
    with pytest.raises(installer.InstallError):
        store.install("tv.kodi.Kodi")
    assert len(tries) == 1


def test_real_runner_streams_lines(tmp_path):
    from faction.pkg import system
    lines = []
    r = system.Runner().stream(["sh", "-c", "echo one; echo two; echo oops >&2; exit 3"], lines.append, timeout=10)
    assert lines == ["one", "two"] and r.returncode == 3 and r.stdout == "one\ntwo\n" and r.stderr.strip() == "oops"
    with pytest.raises(subprocess.TimeoutExpired):
        system.Runner().stream(["sleep", "5"], lines.append, timeout=1)


def test_cli_store_install_goes_through_service(monkeypatch, capsys):
    """faction-pkg store-install (used by faction-paramount's Chrome setup) asks the system
    service, because the TV user can't write the system Flatpak installation."""
    from faction.pkg import cli, client, storage
    calls = []

    def fake_run_job(method, arg=None, progress=None):
        calls.append((method, arg))
        return False, "Couldn't install Google Chrome: error: No space left on device"

    monkeypatch.setattr(storage, "shared_writable", lambda: False)
    monkeypatch.setattr(client, "run_job", fake_run_job)
    rc = cli.main(["store-install", "com.google.Chrome", "--name", "Google Chrome"])
    assert rc == 1
    assert calls == [("store_install", ("com.google.Chrome", "Google Chrome"))]
    assert "No space left on device" in capsys.readouterr().err


def test_client_store_install_over_dbus(env, runner, monkeypatch):
    """The client side faction-paramount uses: StoreInstall with two arguments, then waits for
    that job's JobFinished."""
    import asyncio
    import shutil
    from faction.common import bus
    from faction.pkg import client
    from faction.pkg.service import Packages

    if not shutil.which("dbus-daemon"):
        pytest.skip("dbus-daemon unavailable")
    monkeypatch.setattr(store, "_flatpak_roots", lambda: [env])

    async def check():
        service = Packages(asyncio.get_running_loop())
        server = await bus.serve("Packages", service)
        try:
            # Progress lines are best-effort for the CLI: with this instant fake install they can
            # all be sent before the job id comes back, so only the result is checked.
            ok, msg = await asyncio.wait_for(
                client._job("store_install", ("tv.kodi.Kodi", "Kodi"), lambda p, m: None), 5)
            assert ok, msg
            assert "Kodi" in msg
        finally:
            service.pool.shutdown()
            server.disconnect()

    with subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address"],
                          stdout=subprocess.PIPE, text=True) as daemon:
        try:
            monkeypatch.setenv("DBUS_SYSTEM_BUS_ADDRESS", daemon.stdout.readline().strip())
            asyncio.run(check())
        finally:
            daemon.terminate()
