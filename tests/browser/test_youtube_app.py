"""The YouTube app (browser/youtube): launcher flags, extension package, and in a real Chromium
that the page and every request describe the same TV device (youtube.com/tv turns others away)."""
import functools
import os
import sys
import http.server
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "browser/youtube"
EXT = APP / "extension"
LAUNCHER = APP / "bin/faction-youtube"


def manifest():
    return json.loads((EXT / "manifest.json").read_text())


def test_manifest_files_exist():
    m = manifest()
    files = [m["background"]["service_worker"], *m["icons"].values()]
    for cs in m["content_scripts"]:
        files += cs["js"]
    files += [r["path"] for r in m["declarative_net_request"]["rule_resources"]]
    for f in files:
        assert (EXT / f).is_file(), f
    assert m["manifest_version"] == 3
    identity = next(cs for cs in m["content_scripts"] if "content/tv-identity.js" in cs["js"])
    assert identity["world"] == "MAIN" and identity["run_at"] == "document_start" and identity["all_frames"]


def test_client_hint_rule_covers_navigations():
    # Without an explicit resourceTypes list DNR skips main_frame, and the page load itself
    # would still say "Chromium / Linux".
    rules = json.loads((EXT / "rules/client-hints.json").read_text())
    cond = rules[0]["condition"]
    assert "main_frame" in cond["resourceTypes"] and "youtube.com" in cond["requestDomains"]
    headers = {h["header"]: h for h in rules[0]["action"]["requestHeaders"]}
    assert headers["sec-ch-ua-platform"]["value"] == '"Starboard"'


def test_scripts_parse():
    subprocess.run(["bash", "-n", str(LAUNCHER)], check=True)
    subprocess.run(["bash", "-n", str(ROOT / "browser/install.sh")], check=True)
    if shutil.which("node"):
        for f in EXT.rglob("*.js"):
            r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
            assert r.returncode == 0, f"{f}: {r.stderr}"


def run_launcher(tmp_path, extra_env=None):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    fake = bindir / "chromium-browser"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(0o755)
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(tmp_path / "home"), "XDG_RUNTIME_DIR": str(tmp_path),
           "FACTION_TIER": "full", "FACTION_YOUTUBE_EXT": str(EXT), "FACTION_YOUTUBE_ENGINE": "builtin",
           "FACTION_YOUTUBE_EXTENSION": "on", "FACTION_YOUTUBE_SPLASH": str(tmp_path / "none.html"),
           **(extra_env or {})}
    return subprocess.run(["bash", str(LAUNCHER)], env=env, capture_output=True, text=True,
                          check=True).stdout.splitlines()


def test_launcher_runs_its_own_tv_instance(tmp_path):
    args = run_launcher(tmp_path)
    home = tmp_path / "home"
    # Own instance: an open browser window would otherwise take the launch and ignore --user-agent.
    assert f"--user-data-dir={home}/.local/share/faction/youtube" in args
    assert "--app=https://www.youtube.com/tv" in args and "--kiosk" in args
    ua = next(a for a in args if a.startswith("--user-agent=")).split("=", 1)[1]
    assert "Cobalt/27" in ua and "Starboard/" in ua and "F4CTi0N_DESKTOP_" in ua
    ext = next(a for a in args if a.startswith("--load-extension=")).split("=", 1)[1]
    assert ext == f"{home}/.local/share/faction/youtube-extension"
    assert (Path(ext) / "manifest.json").is_file()
    disabled = [a for a in args if a.startswith("--disable-features=")]
    assert len(disabled) == 1 and "DisableLoadExtensionCommandLineSwitch" in disabled[0]
    assert "NativeNotifications" in disabled[0]


def test_notifications_native_when_shell_serves_them(tmp_path):
    busctl = tmp_path / "bin" / "busctl"
    busctl.parent.mkdir(exist_ok=True)
    busctl.write_text('#!/bin/sh\necho "b true"\n')
    busctl.chmod(0o755)
    disabled = [a for a in run_launcher(tmp_path) if a.startswith("--disable-features=")]
    assert len(disabled) == 1 and "NativeNotifications" not in disabled[0].split("=", 1)[1].split(",")


def test_extension_is_off_by_default(tmp_path):
    args = run_launcher(tmp_path, {"FACTION_YOUTUBE_EXTENSION": ""})
    assert not any(a.startswith("--load-extension=") for a in args)
    assert "--app=https://www.youtube.com/tv" in args


def test_splash_opens_first_then_hands_over(tmp_path):
    splash = APP / "splash.html"
    args = run_launcher(tmp_path, {"FACTION_YOUTUBE_SPLASH": str(splash)})
    assert f"--app=file://{splash}#https%3A%2F%2Fwww.youtube.com%2Ftv" in args
    html = splash.read_text()
    assert "location.replace(target)" in html and "https://www.youtube.com/tv" in html


def test_user_agent_setting_overrides(tmp_path):
    cfg = tmp_path / "cfg/faction"
    cfg.mkdir(parents=True)
    (cfg / "settings.json").write_text(json.dumps({"youtube.user_agent": "Mozilla/5.0 (PS4; Leanback Shell) Cobalt/25.lts"}))
    args = run_launcher(tmp_path, {"XDG_CONFIG_HOME": str(tmp_path / "cfg")})
    assert "--user-agent=Mozilla/5.0 (PS4; Leanback Shell) Cobalt/25.lts" in args


def test_shell_prefers_the_youtube_app():
    src = (ROOT / "shell/faction_shell/backend.py").read_text()
    assert '"youtube": [["faction-youtube"],' in src
    install = (ROOT / "browser/install.sh").read_text()
    assert "youtube/bin/faction-youtube" in install and "youtube/splash.html" in install and "youtube/extension" in install


# ---------------------------------------------------------------- real Chromium

UA = ("Mozilla/5.0 (X11; Linux x86_64) Cobalt/27.lts.3.1040976-gold (unlike Gecko) v8/13.8.258.54-jit gles "
      "Starboard/18, F4CTi0N_DESKTOP_x8664_2026/1.0 (F4CTi0N, Linux) org.faction.youtube/1.0")


@pytest.fixture
def header_server():
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Accept-CH", "Sec-CH-UA-Platform-Version, Sec-CH-UA-Full-Version-List, Sec-CH-UA-Model")
            self.end_headers()
            self.wfile.write(b"<!doctype html><title>tv</title><p>tv</p>")

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", seen
    srv.shutdown()


def local_copy(tmp_path):
    """The extension, aimed at 127.0.0.1 instead of YouTube's hosts."""
    ext = tmp_path / "ext"
    shutil.copytree(EXT, ext)
    m = json.loads((ext / "manifest.json").read_text())
    for cs in m["content_scripts"]:
        cs["matches"] = ["http://127.0.0.1/*"]
    m["host_permissions"] = ["http://127.0.0.1/*"]
    (ext / "manifest.json").write_text(json.dumps(m))
    rules = json.loads((ext / "rules/client-hints.json").read_text())
    rules[0]["condition"]["requestDomains"] = ["127.0.0.1"]
    (ext / "rules/client-hints.json").write_text(json.dumps(rules))
    return ext


def test_page_and_requests_say_tv(tmp_path, header_server):
    sync = pytest.importorskip("playwright.sync_api")
    base, seen = header_server
    ext = local_copy(tmp_path)
    with sync.sync_playwright() as p:
        try:
            ctx = p.chromium.launch_persistent_context(
                str(tmp_path / "profile"), channel="chromium", headless=True,
                args=[f"--user-agent={UA}", f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
        except Exception as e:  # browser binary missing
            pytest.skip(f"chromium unavailable: {e}")
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.wait_for_timeout(1000)          # let the rules index
            page.goto(base + "/tv")
            page.goto(base + "/tv#/watch")
            page.goto(base + "/tv2")             # second navigation carries the Accept-CH hints
            js = page.evaluate("""async () => ({
                brands: navigator.userAgentData.brands, platform: navigator.userAgentData.platform,
                high: await navigator.userAgentData.getHighEntropyValues(['fullVersionList', 'model']),
                ua: navigator.userAgent })""")
            assert js["brands"] == [{"brand": "F4CTi0N", "version": "27"}]
            assert js["platform"] == "Starboard" and js["ua"] == UA
            assert js["high"]["fullVersionList"] == [{"brand": "F4CTi0N", "version": "27.lts.3"}]

            navs = [h for path, h in seen if path.startswith("/tv")]
            assert navs, seen
            for h in navs:
                assert h["user-agent"] == UA
                assert h.get("sec-ch-ua") == '"F4CTi0N";v="27"', h
                assert h.get("sec-ch-ua-platform") == '"Starboard"', h
                assert "sec-ch-ua-full-version-list" not in h and "sec-ch-ua-model" not in h, h

            # YouTube's Exit (window.close) closes the app window.
            with page.expect_event("close", timeout=5000):
                page.evaluate("window.close()")
        finally:
            ctx.close()


def test_software_fallback(tmp_path):
    args = run_launcher(tmp_path, {"FACTION_YOUTUBE_GPU": "off"})
    assert "--disable-gpu" in args and "--disable-accelerated-video-decode" in args
    assert not any("AcceleratedVideoDecodeLinuxGL" in arg for arg in args)


def test_all_settings_read_in_one_go(tmp_path):
    cfg = tmp_path / "cfg/faction"
    cfg.mkdir(parents=True)
    (cfg / "settings.json").write_text(json.dumps({"youtube.gpu": "off", "youtube.extension": "off",
                                                   "youtube.user_agent": "UA/1"}))
    args = run_launcher(tmp_path, {"XDG_CONFIG_HOME": str(tmp_path / "cfg"), "FACTION_YOUTUBE_EXTENSION": ""})
    assert "--disable-gpu" in args and "--user-agent=UA/1" in args
    assert not any(a.startswith("--load-extension=") for a in args)
    src = LAUNCHER.read_text()
    assert src.count("python3 -") == 1          # one interpreter start per launch, not one per setting
    assert not re.search(r"\$\(setting ", src)    # every setting comes from that one call


def test_vacuumtube_detected_without_running_flatpak(tmp_path):
    """auto engine: VacuumTube counts as installed when its deploy dir exists (no `flatpak info`)."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "flatpak").write_text('#!/bin/sh\n[ "$1" = run ] || exit 9\nprintf "%s\\n" "flatpak" "$@"\n')
    (bindir / "flatpak").chmod(0o755)
    data = tmp_path / "data"
    (data / "flatpak/app/rocks.shy.VacuumTube/current/active").mkdir(parents=True)
    args = run_launcher(tmp_path, {"FACTION_YOUTUBE_ENGINE": "", "XDG_DATA_HOME": str(data)})
    assert args[:3] == ["flatpak", "run", "rocks.shy.VacuumTube"]


LONGPRESS = APP / "longpress.js"
RELAY = APP / "bin/faction-devtools-relay"


def test_longpress_is_injected_not_an_extension():
    launcher = LAUNCHER.read_text()
    assert "FACTION_DEVTOOLS_INJECT" in launcher and "youtube.longpress" in launcher
    assert "longpress" not in (EXT / "manifest.json").read_text()
    assert not (APP / "longpress").exists()          # no second extension: extensions caused the gray screen
    assert "longpress.js" in (ROOT / "browser/install.sh").read_text()


def test_relay_injects_script_into_pages_and_hides_its_answers(tmp_path):
    script = tmp_path / "inject.js"
    script.write_text("/*marker*/")
    fake = tmp_path / "chromium"
    fake.write_text(r"""#!/usr/bin/python3
import json, os, sys
r, w = os.fdopen(3, "rb", 0), os.fdopen(4, "wb", 0)
buf = b""
def get():
    global buf
    while b"\0" not in buf:
        d = r.read(65536)
        if not d: return None
        buf += d
    m, buf = buf.split(b"\0", 1)
    return json.loads(m)
first = get()                       # Target.setAutoAttach
w.write(json.dumps({"id": first["id"], "result": {}}).encode() + b"\0")
w.write(json.dumps({"method": "Target.attachedToTarget", "params": {"sessionId": "S1", "targetInfo": {"type": "page"}}}).encode() + b"\0")
got = [first["method"]]
for _ in range(2):
    m = get(); got.append((m["method"], m.get("sessionId"), "marker" in json.dumps(m)))
open(sys.argv[1], "w").write(json.dumps(got))
""")
    fake.chmod(0o755)
    out = tmp_path / "got.json"
    sock = tmp_path / "s.sock"
    env = {**os.environ, "FACTION_DEVTOOLS_INJECT": str(script)}
    subprocess.run([sys.executable, str(RELAY), str(sock), "--", str(fake), str(out)], env=env, timeout=20, check=False)
    got = json.loads(out.read_text())
    assert got[0] == "Target.setAutoAttach"
    assert got[1] == ["Page.addScriptToEvaluateOnNewDocument", "S1", True]
    assert got[2] == ["Runtime.evaluate", "S1", True]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_longpress_synthesises_repeats_only_for_a_hold(tmp_path):
    harness = tmp_path / "t.js"
    harness.write_text(r"""
const L = {}; const seen = [];
global.window = global; global.addEventListener = (t, f) => (L[t] = L[t] || []).push(f);
global._w = { addEventListener: (t, f) => (L[t] = L[t] || []).push(f) };
global.location = { hostname: "www.youtube.com" };
global.document = { activeElement: null, body: { isConnected: true, dispatchEvent: (e) => seen.push(e) } };
global.KeyboardEvent = class { constructor(t, i) { Object.assign(this, i, { type: t }); } };
require(process.argv[2]);
const fire = (t, o) => L[t].forEach((f) => f({ isTrusted: true, key: "Enter", target: global.document.body, ...o }));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  fire("keydown", { repeat: false }); await sleep(150); fire("keyup", {});
  if (seen.length) throw new Error("tap produced repeats");
  fire("keydown", { repeat: false }); await sleep(800); fire("keyup", {});
  const n = seen.length; if (n < 2 || !seen.every((e) => e.repeat && e.type === "keydown")) throw new Error("hold: " + n);
  await sleep(300); if (seen.length !== n) throw new Error("kept repeating after keyup");
  seen.length = 0;
  fire("keydown", { repeat: false }); fire("keydown", { repeat: true }); await sleep(800); fire("keyup", {});
  if (seen.length) throw new Error("doubled real repeats");
  console.log("ok");
})();
""")
    r = subprocess.run(["node", str(harness), str(LONGPRESS)], capture_output=True, text=True)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr


# ---------------------------------------------------------------- picture-in-picture relay

RELAY = APP / "bin/faction-devtools-relay"


def test_launcher_runs_chromium_under_the_relay(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    relay = bindir / "faction-devtools-relay"
    relay.write_text('#!/bin/sh\nprintf "relay\\n"; printf "%s\\n" "$@"\n')
    relay.chmod(0o755)
    args = run_launcher(tmp_path)
    assert args[0] == "relay" and args[1] == f"{tmp_path}/faction/youtube-devtools.sock" and args[2] == "--"
    assert args[3].endswith("chromium-browser") and "--app=https://www.youtube.com/tv" in args
    plain = run_launcher(tmp_path, {"FACTION_YOUTUBE_PIP": "off"})
    assert plain[0] != "relay"


def test_relay_pipes_devtools_to_a_private_socket(tmp_path):
    import os
    import socket
    import sys
    import time
    # a "browser" that answers each NUL-ended message on fd 3 with {"echo": ...} on fd 4
    fake = tmp_path / "fake-chrome"
    fake.write_text(f"""#!{sys.executable}
import json, os, sys
assert "--remote-debugging-pipe" in sys.argv
buf = b""
while True:
    d = os.read(3, 65536)
    if not d:
        break
    buf += d
    while b"\\0" in buf:
        m, buf = buf.split(b"\\0", 1)
        msg = json.loads(m)
        if msg.get("method") == "quit":
            sys.exit(3)
        os.write(4, json.dumps({{"echo": msg["id"]}}).encode()[:5])   # split across writes
        os.write(4, json.dumps({{"echo": msg["id"]}}).encode()[5:] + b"\\0")
""")
    fake.chmod(0o755)
    sock = tmp_path / "run/faction/dt.sock"
    proc = subprocess.Popen([sys.executable, str(RELAY), str(sock), "--", str(fake)])
    try:
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)
        assert sock.exists() and (os.stat(sock).st_mode & 0o777) == 0o600
        c = socket.socket(socket.AF_UNIX)
        c.connect(str(sock))
        c.settimeout(5)
        c.sendall(b'{"id": 1, "method": "a"}\0{"id": 2, "method": "b"}\0')
        buf = b""
        while buf.count(b"\0") < 2:
            buf += c.recv(4096)
        assert [json.loads(m) for m in buf.split(b"\0") if m] == [{"echo": 1}, {"echo": 2}]
        c2 = socket.socket(socket.AF_UNIX)       # a new client replaces the old one
        c2.connect(str(sock))
        c2.settimeout(5)
        time.sleep(0.2)
        c2.sendall(b'{"id": 3, "method": "c"}\0')
        buf = b""
        while b"\0" not in buf:
            buf += c2.recv(4096)
        assert json.loads(buf.split(b"\0")[0]) == {"echo": 3}
        c2.sendall(b'{"id": 4, "method": "quit"}\0')
        assert proc.wait(10) == 3                # the browser's exit status
        assert not sock.exists()
    finally:
        if proc.poll() is None:
            proc.kill()


# ---------------------------------------------------------------- H.264-only (power saving)

CODEC = APP / "codec.js"


_CODEC_HARNESS = r"""
const mode = process.argv[3], hw = JSON.parse(process.argv[4]);   // which codecs the "GPU" decodes
global.window = global;
global.location = { hostname: "www.youtube.com" };
if (mode !== "none") global.__factionCodecMode = mode;
global.MediaSource = { isTypeSupported: () => true };
global.HTMLMediaElement = function () {};
HTMLMediaElement.prototype.canPlayType = () => "probably";
const info = async (c) => {
  const v = c.video.contentType, k = /avc1/.test(v) ? "h264" : /vp09/.test(v) ? "vp9" : "av1";
  return { supported: true, powerEfficient: hw.includes(k) };
};
Object.defineProperty(global, "navigator", { value: { mediaCapabilities: { decodingInfo: info } }, configurable: true });
require(process.argv[2]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  await sleep(50);
  const ok = (c) => MediaSource.isTypeSupported(c);
  console.log(JSON.stringify({ vp9: ok('video/webm; codecs="vp09.00.40.08"'), av1: ok('video/mp4; codecs="av01.0.05M.08"'),
    h264: ok('video/mp4; codecs="avc1.640028"'), opus: ok('audio/webm; codecs="opus"'),
    canPlay: (new HTMLMediaElement()).canPlayType('video/webm; codecs="vp9"') !== "" }));
})();
"""


def _codec(tmp_path, mode, hw):
    harness = tmp_path / "t.js"
    harness.write_text(_CODEC_HARNESS)
    r = subprocess.run(["node", str(harness), str(CODEC), mode, json.dumps(hw)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_codec_auto_hides_only_what_the_gpu_cannot_decode(tmp_path):
    macbook = _codec(tmp_path, "auto", ["h264"])
    assert macbook == {"vp9": False, "av1": False, "h264": True, "opus": True, "canPlay": False}
    gaming_pc = _codec(tmp_path, "auto", ["h264", "vp9", "av1"])
    assert gaming_pc["vp9"] and gaming_pc["av1"] and gaming_pc["h264"]
    vp9_only = _codec(tmp_path, "auto", ["h264", "vp9"])
    assert vp9_only["vp9"] and not vp9_only["av1"]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_codec_auto_changes_nothing_when_it_cannot_tell(tmp_path):
    for hw in ([], ["vp9", "av1"]):          # no hardware decode at all, or H.264 not among them
        r = _codec(tmp_path, "auto", hw)
        assert r["vp9"] and r["av1"] and r["h264"]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_codec_forced_and_off_modes(tmp_path):
    forced = _codec(tmp_path, "h264", ["h264", "vp9", "av1"])
    assert not forced["vp9"] and not forced["av1"] and forced["h264"] and forced["opus"]
    off = _codec(tmp_path, "any", ["h264"])
    assert off["vp9"] and off["av1"]


def test_codec_script_is_wired_into_launcher_and_install():
    launcher = LAUNCHER.read_text()
    assert "youtube.codec" in launcher and "codec.js" in launcher
    assert "codec.js" in (ROOT / "browser/install.sh").read_text()
