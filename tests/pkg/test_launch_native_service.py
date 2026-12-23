import io
import json
import struct

from faction.common import paths
from faction.pkg import installer, launch, nativehost, registry, service

from pkghelpers import WEB, make_pkg


def test_launch_web_app(env, runner):
    installer.install(str(make_pkg(env / "t.faction", {**WEB, "user_agent": "TV/1"}, {"index.html": "x"})),
                      accept_risk=True)
    launch.launch(WEB["id"])
    cmd, e, cwd = runner.spawned[0]
    assert cmd[0] == "chromium-browser"
    assert cmd[1] == "--app=" + (paths.APPS_DIR / WEB["id"] / "index.html").as_uri()
    assert "--user-agent=TV/1" in cmd and not any(c.startswith("--user-data-dir") for c in cmd)
    assert e["FACTION_APP_ID"] == WEB["id"] and e["FACTION_APP_DATA"].endswith("appdata/" + WEB["id"])
    assert ["gdbus", "call", "--session", "--dest", "org.faction.Input", "--object-path",
            "/org/faction/Input", "--method", "org.faction.Input.SetProfile", "dpad"] in runner.calls


def test_launch_commands_by_type(env, runner):
    assert launch.command_for({"id": "a", "type": "flatpak", "entry": "org.x.Y"})[0] == ["flatpak", "run", "org.x.Y"]
    assert launch.command_for({"id": "a", "type": "android", "entry": "com.x",
                               "android_package": "com.x"})[0] == ["waydroid", "app", "launch", "com.x"]


def _frame(obj):
    b = json.dumps(obj).encode()
    return struct.pack("<I", len(b)) + b


def _talk(msgs):
    out = io.BytesIO()
    nativehost.main(io.BytesIO(b"".join(_frame(m) for m in msgs)), out)
    out.seek(0)
    res = []
    while (hdr := out.read(4)):
        res.append(json.loads(out.read(struct.unpack("<I", hdr)[0])))
    return res


def test_native_host(env, runner):
    paths.DOWNLOADS.mkdir(parents=True)
    pkg = make_pkg(paths.DOWNLOADS / "Tube.faction", WEB, {"index.html": "x"})
    outside = make_pkg(env / "elsewhere.faction", WEB, {"index.html": "x"})
    r = _talk([{"cmd": "ping"}, {"cmd": "is_installable", "name": "x.zip"},
               {"cmd": "inspect", "path": str(pkg)}, {"cmd": "inspect", "path": str(outside)},
               {"cmd": "install", "path": str(pkg)},
               {"cmd": "install", "path": str(pkg), "accept_risk": True}])
    assert r[0] == {"ok": True} and r[1]["installable"]
    assert r[2]["result"]["manifest"]["id"] == WEB["id"]
    assert not r[3]["ok"] and "Downloads" in r[3]["error"]
    assert not r[4]["ok"] and r[4]["needs_confirmation"]["official"] is False
    assert r[5]["ok"] and registry.get(WEB["id"])


def test_service_arg_and_job_results(env, runner):
    assert service.parse_install_arg("alice/tube") == ("alice/tube", None, False)
    assert service.parse_install_arg('{"src":"x.zip","choice":1,"accept_risk":true}') == ("x.zip", 1, True)
    pkg = str(make_pkg(env / "t.faction", WEB, {"index.html": "x"}))
    fn = lambda prog, s, c, a: installer.install(s, c, prog, accept_risk=a).to_json()  # noqa: E731
    ok, msg = service.run_job(fn, (None, pkg, None, False))
    assert not ok and json.loads(msg)["needs_confirmation"]["risk"] == "low"
    ok, msg = service.run_job(fn, (None, pkg, None, True))
    assert ok and json.loads(msg)["id"] == WEB["id"]
    ok, msg = service.run_job(fn, (None, str(env / "missing.faction"), None, True))
    assert not ok and "not found" in msg


def test_service_introspection():
    import asyncio
    svc = service.Packages(asyncio.new_event_loop())
    xml = svc.introspect().tostring() if hasattr(svc.introspect(), "tostring") else ""
    names = {m.name for m in svc.introspect().methods}
    assert {"Inspect", "Install", "Remove", "List", "CheckUpdates", "UpdateAll", "Launch",
            "Catalog", "RefreshCatalog"} <= names
    assert {s.name for s in svc.introspect().signals} >= {"JobProgress", "JobFinished", "AppsChanged",
                                                          "AddonsUpdated"}
    del xml


def test_run_skips_the_full_cli(tmp_path):
    """`faction-pkg run` is on every app launch: it must not import the store/installer stack."""
    import subprocess
    import sys
    from pathlib import Path
    src = Path(__file__).resolve().parents[2] / "src"
    code = ("import runpy, sys\nsys.argv = ['faction-pkg', 'run', 'no.such.app']\n"
            "try:\n    runpy.run_module('faction.pkg', run_name='__main__')\n"
            "except SystemExit as e:\n    print(e.code, 'faction.pkg.catalog' in sys.modules)\n")
    env = {"PYTHONPATH": str(src), "HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"}
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert r.stdout.split() == ["1", "False"], r.stdout + r.stderr
    assert "no.such.app is not installed" in r.stderr


def test_android_apps_open_through_waydroid_launch(env, runner):
    runner.tools.add(launch.WAYDROID_LAUNCH)
    cmd = launch.command_for({"id": "a", "type": "android", "entry": "com.x", "android_package": "com.x"})[0]
    assert cmd == [launch.WAYDROID_LAUNCH, "app", "launch", "com.x"]


def test_service_lists_running_installs_for_the_shell(env, runner):
    """Jobs() lets the shell show (and re-find after a restart) installs in progress."""
    import asyncio
    import threading
    loop = asyncio.new_event_loop()
    svc = service.Packages(loop)
    gate, finished = threading.Event(), []
    svc.JobFinished = lambda job, ok, msg: finished.append((job, ok, msg))

    def slow(progress, app_id):
        progress(40, "Downloading 1 of 2")
        gate.wait(5)
        raise installer.InstallError("Couldn't install Kodi: error: Timeout was reached")

    async def scenario():
        job = svc._job(slow, "tv.kodi.Kodi", info={"id": "tv.kodi.Kodi", "name": "Kodi", "store": True})
        for _ in range(100):
            await asyncio.sleep(0.01)
            jobs = json.loads(svc.jobs())
            if jobs and jobs[0]["percent"] == 40:
                break
        assert jobs == [{"job": job, "kind": "install", "id": "tv.kodi.Kodi", "name": "Kodi", "icon": "",
                         "store": True, "percent": 40, "message": "Downloading 1 of 2"}]
        gate.set()
        for _ in range(100):
            await asyncio.sleep(0.01)
            if finished:
                break
        assert json.loads(svc.jobs()) == []
        assert finished[0][0] == job and finished[0][1] is False and "Timeout" in finished[0][2]
    loop.run_until_complete(scenario())
    loop.close()


def test_install_job_names():
    assert service._install_name('{"src": "/x/y.faction", "name": "Tube"}', "/x/y.faction") == "Tube"
    assert service._install_name("/media/usb/cool-app.zip", "/media/usb/cool-app.zip") == "cool-app.zip"
    assert service._install_name("https://github.com/a/b/releases/x.faction?dl=1", "https://github.com/a/b/releases/x.faction?dl=1") == "x.faction"
