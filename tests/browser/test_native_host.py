"""faction-browser-host: framing, path safety, and D-Bus flows against fake services."""
import asyncio
import importlib.machinery
import importlib.util
import io
import json
import struct
from pathlib import Path

import pytest

HOST = Path(__file__).resolve().parents[2] / "browser/native-host/faction-browser-host"


def load_host():
    loader = importlib.machinery.SourceFileLoader("faction_browser_host", str(HOST))
    spec = importlib.util.spec_from_loader("faction_browser_host", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


h = load_host()


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    d = tmp_path / "Downloads"
    (d / "Apps").mkdir(parents=True)
    monkeypatch.setenv("XDG_DOWNLOAD_DIR", str(d))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(h, "downloads_dir", lambda: d)
    return d


class FakePackages:
    def __init__(self, installable=True, ok=True):
        self.installable, self.ok = installable, ok
        self.progress, self.finished = [], []
        self.installed = []

    async def call_inspect(self, path):
        if not self.installable:
            return json.dumps({"installable": False, "reason": "no faction.json in bundle"})
        return json.dumps({"installable": True, "id": "io.example.tube", "name": "Tube", "version": "1.2.0", "type": "web"})

    def on_job_progress(self, cb): self.progress.append(cb)
    def on_job_finished(self, cb): self.finished.append(cb)
    def off_job_progress(self, cb): self.progress.remove(cb)
    def off_job_finished(self, cb): self.finished.remove(cb)

    async def call_install(self, path):
        self.installed.append(path)
        job = "job-1"
        # A signal for another job must be ignored; ours arrive after Install returns.
        loop = asyncio.get_running_loop()
        loop.call_soon(lambda: [cb("job-0", 50, "other") for cb in self.progress])
        loop.call_soon(lambda: [cb(job, 40, "Extracting") for cb in self.progress])
        loop.call_soon(lambda: [cb(job, self.ok, "done" if self.ok else "bad signature") for cb in self.finished])
        return job


class FakeShell:
    def __init__(self, accept):
        self.accept, self.requests = accept, []

    async def call_prompt(self, req):
        self.requests.append(json.loads(req))
        return json.dumps({"accepted": self.accept})


def make_host(packages=None, shell=None, input_=None):
    services = {"Packages": packages, "Shell": shell, "Input": input_}

    async def proxy(component):
        if services.get(component) is None:
            raise RuntimeError(f"{component} not on bus")
        return services[component]

    return h.Host(proxy=proxy)


def run(host, msg):
    out = []
    asyncio.run(host.handle(msg, out.append))
    return out


def test_framing_roundtrip():
    buf = io.BytesIO(h.encode_message({"t": "ping"}) + h.encode_message({"t": "x", "s": "é"}))
    assert h.read_message(buf) == {"t": "ping"}
    assert h.read_message(buf) == {"t": "x", "s": "é"}
    assert h.read_message(buf) is None


def test_oversized_message_rejected():
    with pytest.raises(ValueError):
        h.read_message(io.BytesIO(struct.pack("=I", 10 * 1024 * 1024)))


def test_ping_without_faction(monkeypatch):
    monkeypatch.setenv("FACTION_TIER", "lite")
    [r] = run(make_host(), {"t": "ping"})
    assert r["ok"] and r["faction"] is False and r["tier"] == "lite"


def test_ping_with_faction():
    [r] = run(make_host(FakePackages()), {"t": "ping"})
    assert r["faction"] is True


def test_inspect_installable_writes_claim(downloads, tmp_path):
    f = downloads / "Apps/tube.faction"
    f.write_bytes(b"PK")
    [r] = run(make_host(FakePackages()), {"t": "inspect", "path": str(f)})
    assert r["ok"] and r["installable"] and r["manifest"]["name"] == "Tube"
    claims = list((tmp_path / "run/faction/browser-claims").iterdir())
    assert len(claims) == 1 and claims[0].read_text() == str(f.resolve())


def test_inspect_not_installable(downloads):
    f = downloads / "bundle.zip"
    f.write_bytes(b"PK")
    [r] = run(make_host(FakePackages(installable=False)), {"t": "inspect", "path": str(f)})
    assert r["ok"] and not r["installable"] and "faction.json" in r["reason"]


@pytest.mark.parametrize("bad", ["/etc/passwd", "", None])
def test_paths_outside_downloads_refused(downloads, bad):
    [r] = run(make_host(FakePackages()), {"t": "inspect", "path": bad})
    assert r["ok"] is False


def test_symlink_escape_refused(downloads, tmp_path):
    secret = tmp_path / "secret.faction"
    secret.write_text("x")
    link = downloads / "Apps/evil.faction"
    link.symlink_to(secret)
    [r] = run(make_host(FakePackages()), {"t": "inspect", "path": str(link)})
    assert r["ok"] is False


def test_install_streams_only_our_job(downloads):
    f = downloads / "Apps/tube.faction"
    f.write_bytes(b"PK")
    pk = FakePackages()
    out = run(make_host(pk), {"t": "install", "path": str(f)})
    assert pk.installed == [str(f.resolve())]
    assert all(m.get("job") == "job-1" for m in out)
    assert out[-1] == {"t": "done", "job": "job-1", "ok": True, "message": "done"}
    assert any(m.get("message") == "Extracting" for m in out)
    assert pk.progress == [] and pk.finished == [], "signal handlers removed"


def test_install_failure_reported(downloads):
    f = downloads / "Apps/tube.faction"
    f.write_bytes(b"PK")
    out = run(make_host(FakePackages(ok=False)), {"t": "install", "path": str(f)})
    assert out[-1]["ok"] is False and out[-1]["message"] == "bad signature"


def test_install_without_faction_reports_done_false(downloads):
    f = downloads / "Apps/tube.faction"
    f.write_bytes(b"PK")
    [r] = run(make_host(), {"t": "install", "path": str(f)})
    assert r["t"] == "done" and r["ok"] is False


@pytest.mark.parametrize("accept", [True, False])
def test_shell_prompt_fallback(downloads, accept):
    f = downloads / "Apps/tube.faction"
    f.write_bytes(b"PK")
    sh = FakeShell(accept)
    [r] = run(make_host(FakePackages(), sh), {"t": "prompt", "path": str(f), "manifest": {"name": "Tube"}})
    assert r == {"ok": True, "accepted": accept}
    assert sh.requests[0]["title"] == "Install Tube?"


def test_serve_loop_handles_several_messages(downloads):
    stdin = io.BytesIO(h.encode_message({"t": "ping"}) + h.encode_message({"t": "nope"}))
    stdout = io.BytesIO()
    asyncio.run(h.serve(stdin, stdout, make_host(FakePackages())))
    stdout.seek(0)
    replies = []
    while (m := h.read_message(stdout)) is not None:
        replies.append(m)
    assert len(replies) == 2
    assert {r.get("faction") for r in replies} >= {True}
    assert any("unknown request" in r.get("error", "") for r in replies)


class FakeInput:
    def __init__(self):
        self.calls = []

    async def call_set_mouse_mode(self, on):
        self.calls.append(on)


def test_cursor_mode_turns_on_system_mouse_mode():
    inp = FakeInput()
    [r] = run(make_host(input_=inp), {"t": "mouse", "on": True})
    assert r == {"t": "mouse", "ok": True} and inp.calls == [True]


def test_cursor_mode_without_faction_fails_so_the_drawn_cursor_is_used():
    [r] = run(make_host(), {"t": "mouse", "on": True})
    assert r["ok"] is False
