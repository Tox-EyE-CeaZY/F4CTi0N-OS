import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from faction.common import paths
from faction.pkg import detect, installer
from faction_sdk import cli as sdk

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = sorted((ROOT / "sdk/examples").iterdir())


@pytest.mark.parametrize("kind", ["web", "native", "flatpak", "customization"])
def test_init_validate_build(tmp_path, kind):
    d = tmp_path / "app"
    sdk.init(d, kind, None, "My App", "alice/my-app")
    m, errors, _ = sdk.check_dir(d)
    assert not errors and m.update == {"type": "github", "repo": "alice/my-app", "asset": "*.faction"}
    assert (d / ".github/workflows/release.yml").is_file()
    pkg = sdk.build(d, d / "dist", latest_url="https://example.com/dl")
    assert pkg.name == f"{m.id}-0.1.0.faction"
    res = detect.inspect_file(pkg)
    assert res["installable"], res
    names = zipfile.ZipFile(pkg).namelist()
    assert not any(n.startswith((".github", "dist")) for n in names)
    latest = json.loads((d / "dist/latest.json").read_text())
    assert latest["url"] == f"https://example.com/dl/{pkg.name}" and len(latest["sha256"]) == 64


def test_build_is_reproducible(tmp_path):
    d = tmp_path / "app"
    sdk.init(d, "web", None, None, None)
    a = sdk.build(d, tmp_path / "o1").read_bytes()
    b = sdk.build(d, tmp_path / "o2").read_bytes()
    assert a == b


def test_build_rejects_invalid(tmp_path):
    d = tmp_path / "bad"
    d.mkdir()
    (d / "faction.json").write_text(json.dumps({"id": "a.b", "name": "x", "version": "1", "type": "native",
                                              "entry": "missing"}))
    with pytest.raises(SystemExit):
        sdk.build(d, d / "dist")


def test_built_native_app_installs_executable(env, runner, tmp_path):
    d = tmp_path / "nat"
    sdk.init(d, "native", "io.github.alice.nat", None, None)
    pkg = sdk.build(d, d / "dist")
    installer.install(str(pkg), accept_risk=True)
    assert os.access(paths.APPS_DIR / "io.github.alice.nat/app.py", os.X_OK)


@pytest.mark.parametrize("ex", EXAMPLES, ids=[e.name for e in EXAMPLES])
def test_examples_build(ex, tmp_path):
    m, errors, _ = sdk.check_dir(ex)
    assert not errors, errors
    assert detect.inspect_file(sdk.build(ex, tmp_path))["installable"]


def test_schema_matches_python_validator():
    schema = json.loads((ROOT / "sdk/schema/faction.schema.json").read_text())
    from faction.pkg import manifest as mf
    assert schema["properties"]["type"]["enum"] == list(mf.TYPES)
    assert schema["properties"]["customizations"]["items"]["properties"]["type"]["enum"] == list(mf.CUSTOM_TYPES)


def test_cli_entrypoint(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "sdk/bin/faction-sdk"), "init", str(tmp_path / "x")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([sys.executable, str(ROOT / "sdk/bin/faction-sdk"), "validate", str(tmp_path / "x")],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "ok:" in r.stdout


def test_index_builder(tmp_path):
    sys.path.insert(0, str(ROOT / "sdk/index"))
    import build_index
    (tmp_path / "entries").mkdir()
    good = {"id": "io.github.alice.tube", "repo": "alice/tube", "name": "Tube", "summary": "Lean-back video"}
    (tmp_path / "entries/io.github.alice.tube.json").write_text(json.dumps(good))
    idx, problems = build_index.build(tmp_path, fetch=False)
    assert not problems and idx["addons"][0]["category"] == "other"
    (tmp_path / "entries/wrong-name.json").write_text(json.dumps({**good, "repo": "bad"}))
    _, problems = build_index.build(tmp_path, fetch=False)
    assert any("named" in p for p in problems) and any("owner/name" in p for p in problems)
    official = json.loads((ROOT / "addons/index.json").read_text())
    assert official["version"] == 1 and isinstance(official["addons"], list)
