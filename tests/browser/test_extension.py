"""Static checks on the extension package + runs the JS unit tests with Node when available."""
import base64
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "browser/extension"


def manifest():
    return json.loads((EXT / "manifest.json").read_text())


def extension_id(key_b64: str) -> str:
    h = hashlib.sha256(base64.b64decode(key_b64)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in h)


def test_manifest_files_exist():
    m = manifest()
    files = [m["background"]["service_worker"], m["chrome_url_overrides"]["newtab"], *m["icons"].values()]
    for cs in m["content_scripts"]:
        files += cs["js"]
    files += [r["path"] for r in m["declarative_net_request"]["rule_resources"]]
    for f in files:
        assert (EXT / f).is_file(), f
    assert m["manifest_version"] == 3


def test_newtab_scripts_exist():
    html = (EXT / "newtab/index.html").read_text()
    for src in re.findall(r'(?:src|href)="([^"]+)"', html):
        assert (EXT / "newtab" / src).resolve().is_file(), src


def test_native_host_origin_matches_extension_key():
    ext_id = extension_id(manifest()["key"])
    host = json.loads((ROOT / "browser/native-host/org.faction.browser.json").read_text())
    assert host["name"] == "org.faction.browser"
    assert host["allowed_origins"] == [f"chrome-extension://{ext_id}/"]
    setup = (ROOT / "browser/bin/faction-browser-chrome-setup").read_text()
    assert f"EXT_ID={ext_id}" in setup


def test_background_uses_same_host_name():
    assert 'const HOST = "org.faction.browser"' in (EXT / "background.js").read_text()


def test_json_resources_parse():
    for f in [*EXT.rglob("*.json"), ROOT / "browser/policies/faction.json"]:
        json.loads(f.read_text())


def test_launcher_never_shares_user_data_dir():
    # docs/USERS.md: each profile is a Linux user with its own ~/.config/chromium.
    src = (ROOT / "browser/bin/faction-browser").read_text()
    assert "--user-data-dir" not in "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))


def test_shell_scripts_parse():
    for s in ["bin/faction-browser", "bin/faction-browser-chrome-setup", "install.sh", "native-host/faction-browser-host-flatpak"]:
        subprocess.run(["bash", "-n", str(ROOT / "browser" / s)], check=True)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_js_units():
    files = [str(p) for p in (ROOT / "tests/browser/js").glob("*.test.mjs")]
    r = subprocess.run(["node", "--test", *files], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_js_syntax():
    for f in EXT.rglob("*.js"):
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f}: {r.stderr}"
