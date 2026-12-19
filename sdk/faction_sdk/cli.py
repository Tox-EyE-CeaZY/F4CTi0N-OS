"""faction-sdk CLI.

  faction-sdk init <dir> [--type web|native|flatpak|android] [--id ID] [--name NAME] [--github owner/repo]
  faction-sdk validate <dir | file.faction>
  faction-sdk build <dir> [-o dist] [--latest-url URL]
  faction-sdk install <dir | file.faction>      build + install on this F4CTi0N device (dev loop)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from faction.pkg import detect, manifest as mf, risk

from . import png

EXCLUDE_DIRS = {".git", ".github", "dist", "__pycache__", "node_modules", ".venv", ".idea", ".vscode"}
EXCLUDE_FILES = {".DS_Store", "Thumbs.db"}
ZIP_DATE = (2020, 1, 1, 0, 0, 0)  # reproducible builds
LIB_DIR = Path(__file__).resolve().parent.parent / "lib"
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


# ---------------------------------------------------------------- validate

def check_dir(root: Path) -> tuple[mf.Manifest | None, list[str], list[str]]:
    """Return (manifest, errors, warnings) for an app source directory."""
    errors, warnings = [], []
    mfile = root / mf.MANIFEST_NAME
    if not mfile.is_file():
        return None, [f"{mfile} not found"], []
    try:
        m = mf.loads(mfile.read_text())
    except mf.ManifestError as e:
        return None, e.errors, []
    errors += _check_files(m, lambda rel: (root / rel).is_file(), lambda rel: root / rel, warnings)
    if m.type == "native":
        ep = root / m.entry
        if ep.is_file() and not os.access(ep, os.X_OK):
            warnings.append(f"entry '{m.entry}' is not executable (build will mark it executable)")
    return m, errors, warnings


def _check_files(m: mf.Manifest, exists, local, warnings) -> list[str]:
    errors = []
    for c in m.customizations:
        if not exists(c["path"]) and not (local(c["path"]) and local(c["path"]).is_dir()):
            errors.append(f"customization path '{c['path']}' not found")
        if c["type"] == "theme":
            tp = local(c["path"])
            tj = tp / "theme.json" if tp and tp.is_dir() else tp
            if tj and tj.is_file():
                try:
                    json.loads(tj.read_text())
                except ValueError as e:
                    errors.append(f"theme '{c['path']}': invalid JSON ({e})")
    if m.customizations:
        assessment = risk.assess(m, official=True)
        warnings.append(f"customization risk level: {assessment['risk']} "
                        "(users see a warning before installing)")
    if not m.has_app:
        return errors + _art(m, exists, local, warnings)
    if m.type in ("native", "android") or (m.type == "web" and not m.entry.startswith(("http://", "https://"))):
        if not exists(m.entry):
            errors.append(f"entry '{m.entry}' not found")
    if m.type == "web" and m.entry.startswith("http://"):
        warnings.append("entry uses http://, prefer https://")
    if m.raw.get("flatpakref") and not exists(m.raw["flatpakref"]):
        errors.append(f"flatpakref '{m.raw['flatpakref']}' not found")
    if "keyboard" not in m.input and m.type == "web":
        warnings.append("web app without 'keyboard' input: OSK/phone keyboard hints may be skipped")
    return errors + _art(m, exists, local, warnings)


def _art(m: mf.Manifest, exists, local, warnings) -> list[str]:
    errors = []
    for key, want in (("icon", (512, 512)), ("banner", None)):
        rel = getattr(m, key)
        if not rel:
            warnings.append(f"no {key}: the home screen will use a generated tile")
            continue
        if not exists(rel):
            errors.append(f"{key} '{rel}' not found")
            continue
        p = local(rel)
        dims = png.size(p) if p else None
        if dims is None:
            warnings.append(f"{key} '{rel}' is not a PNG/JPEG F4CTi0N can read")
        elif want and dims != want:
            warnings.append(f"{key} is {dims[0]}x{dims[1]}, recommended 512x512")
        elif key == "banner" and abs(dims[0] / dims[1] - 16 / 9) > 0.02:
            warnings.append(f"banner is {dims[0]}x{dims[1]}, should be 16:9 (1920x1080)")
    if not m.update:
        warnings.append("no 'update' source: installed copies will never auto-update")
    return errors


def validate_package(path: Path) -> tuple[mf.Manifest | None, list[str], list[str]]:
    res = detect.inspect_file(path)
    if not res["installable"]:
        return None, [res.get("reason", "not installable")], []
    return (mf.parse(res["manifest"]) if res.get("manifest") else None), [], []


# ---------------------------------------------------------------- build

def files_for(root: Path, out_dir: Path | None = None) -> list[Path]:
    out = []
    out_res = out_dir.resolve() if out_dir else None
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        dirnames[:] = sorted(n for n in dirnames if n not in EXCLUDE_DIRS
                             and not (out_res and (d / n).resolve() == out_res))
        for f in sorted(filenames):
            if f in EXCLUDE_FILES or f.endswith((".pyc", ".faction")):
                continue
            p = d / f
            if p.is_symlink():
                continue
            out.append(p)
    return out


def build(root: Path, out_dir: Path, latest_url: str | None = None) -> Path:
    m, errors, warnings = check_dir(root)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if errors or m is None:
        raise SystemExit("build failed:\n  " + "\n  ".join(errors))
    out_dir.mkdir(parents=True, exist_ok=True)
    pkg = out_dir / f"{m.id}-{m.version}.faction"
    with zipfile.ZipFile(pkg, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in files_for(root, out_dir):
            rel = p.relative_to(root).as_posix()
            info = zipfile.ZipInfo(rel, ZIP_DATE)
            executable = os.access(p, os.X_OK) or (m.type == "native" and rel == m.entry) or any(
                c["path"] == rel and c["type"] in ("hook", "provider", "service") for c in m.customizations)
            info.external_attr = ((0o100755 if executable else 0o100644) << 16)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, p.read_bytes())
    digest = hashlib.sha256(pkg.read_bytes()).hexdigest()
    (out_dir / (pkg.name + ".sha256")).write_text(f"{digest}  {pkg.name}\n")
    if latest_url:
        url = latest_url.rstrip("/") + "/" + pkg.name if not latest_url.endswith(".faction") else latest_url
        (out_dir / "latest.json").write_text(json.dumps(
            {"version": m.version, "url": url, "sha256": digest}, indent=2) + "\n")
    return pkg


# ---------------------------------------------------------------- init

def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower()) or "app"


def init(root: Path, kind: str, app_id: str | None, name: str | None, github: str | None) -> None:
    if root.exists() and any(root.iterdir()):
        raise SystemExit(f"{root} is not empty")
    root.mkdir(parents=True, exist_ok=True)
    name = name or root.name.replace("-", " ").replace("_", " ").title()
    if not app_id:
        owner = github.split("/")[0].lower() if github else "example"
        app_id = f"io.github.{_slug(owner)}.{_slug(name)}"
    m: dict = {"id": app_id, "name": name, "version": "0.1.0", "type": kind,
               "icon": "icon.png", "banner": "banner.png", "description": f"{name} for F4CTi0N",
               "category": "other", "input": ["dpad"], "permissions": ["network"], "min_faction": "1.0"}
    if kind == "web":
        m["entry"] = "index.html"
        m["input"] = ["dpad", "keyboard"]
        (root / "faction-remote.js").write_text((LIB_DIR / "faction-remote.js").read_text())
        (root / "index.html").write_text(WEB_INDEX.replace("{{NAME}}", name))
    elif kind == "native":
        m["entry"] = "app.py"
        p = root / "app.py"
        p.write_text(NATIVE_APP.replace("{{NAME}}", name))
        p.chmod(0o755)
        shutil.copy(LIB_DIR / "faction_remote.py", root / "faction_remote.py")
    elif kind == "flatpak":
        m["entry"] = "org.example.App"
        m["remote"] = "flathub"
    elif kind == "customization":
        del m["type"]
        m["category"] = "tools"
        m["customizations"] = [
            {"type": "theme", "name": "Theme", "path": "theme"},
            {"type": "provider", "name": "Rows", "path": "provider.py"},
            {"type": "hook", "name": "Watch tracker", "path": "hook.py", "events": ["media.finished"]},
        ]
        (root / "theme").mkdir()
        (root / "theme/theme.json").write_text(json.dumps(THEME, indent=2) + "\n")
        for f, body in (("provider.py", PROVIDER), ("hook.py", HOOK)):
            (root / f).write_text(body)
            (root / f).chmod(0o755)
    elif kind == "android":
        m["entry"] = "app.apk"
        (root / "PUT_YOUR_APK_HERE.txt").write_text("Copy your APK here as app.apk\n")
    else:
        raise SystemExit(f"unknown type {kind}")
    if github:
        m["update"] = {"type": "github", "repo": github, "asset": "*.faction"}
        wf = root / ".github/workflows"
        wf.mkdir(parents=True)
        shutil.copy(TEMPLATES / "github-release.yml", wf / "release.yml")
    (root / mf.MANIFEST_NAME).write_text(json.dumps(m, indent=2) + "\n")
    png.gradient(root / "icon.png", 512, 512, radius=96)
    png.gradient(root / "banner.png", 480, 270)  # 16:9 placeholder; ship 1920x1080
    print(f"created {kind} app {app_id} in {root}")


THEME = {"name": "Midnight", "accent": "#7c5cff", "background": "#0b0d1a",
         "glass": {"tint": 0.12, "blur": 48}, "wallpaper": None, "font": None}

PROVIDER = '''#!/usr/bin/env python3
"""Provider customization: print rows as JSON. Called as `provider.py rows` or `provider.py search <q>`."""
import json
import sys

items = [{"title": f"Item {i}", "subtitle": "From my provider",
          "action": {"type": "url", "url": "https://example.com/"}} for i in range(1, 6)]
if len(sys.argv) > 2 and sys.argv[1] == "search":
    q = sys.argv[2].lower()
    items = [i for i in items if q in i["title"].lower()]
print(json.dumps({"rows": [{"title": "My provider", "items": items}]}))
'''

HOOK = '''#!/usr/bin/env python3
"""Hook customization: gets {"event","data","time"} on stdin. Keep it quick (10 s limit)."""
import json
import os
import sys
from pathlib import Path

msg = json.load(sys.stdin)
log = Path(os.environ.get("FACTION_APP_DATA", ".")) / "events.log"
with log.open("a") as f:
    f.write(json.dumps(msg) + "\\n")
'''

WEB_INDEX = """<!doctype html>
<html><head><meta charset="utf-8"><title>{{NAME}}</title>
<meta name="viewport" content="width=1920">
<style>
 body{margin:0;height:100vh;background:radial-gradient(circle at 20% 10%,#2b3a8f,#0b0d1a);
      color:#fff;font:32px system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center}
 .row{display:flex;gap:40px} .tile{width:320px;height:180px;border-radius:28px;display:flex;align-items:center;justify-content:center;
      background:rgba(255,255,255,.1);backdrop-filter:blur(30px);border:1px solid rgba(255,255,255,.25);transition:transform .15s}
 .tile.faction-focus{transform:scale(1.08);box-shadow:0 0 0 4px #fff,0 20px 60px rgba(0,0,0,.5)}
</style></head>
<body>
 <h1>{{NAME}}</h1>
 <div class="row">
  <div class="tile" data-focusable>One</div><div class="tile" data-focusable>Two</div><div class="tile" data-focusable>Three</div>
 </div>
 <p id="last">Use your remote</p>
 <script src="faction-remote.js"></script>
 <script>
  const nav = LumenRemote.spatialNav();
  LumenRemote.onAction(a => {
    document.getElementById('last').textContent = 'Action: ' + a;
    if (a === 'select') nav.current()?.click();
  });
 </script>
</body></html>
"""

NATIVE_APP = '''#!/usr/bin/env python3
"""{{NAME}}: minimal native F4CTi0N app (PySide6 / QML). Arrow keys + Enter + Esc work with every remote."""
import os
import sys

from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

QML = b"""
import QtQuick
import QtQuick.Window
Window {
  visible: true; visibility: Window.FullScreen; color: "#0b0d1a"; title: "{{NAME}}"
  Row {
    id: row; anchors.centerIn: parent; spacing: 40
    Repeater {
      model: ["One", "Two", "Three"]
      Rectangle {
        width: 320; height: 180; radius: 28
        color: activeFocus ? "#40ffffff" : "#1affffff"; border.color: "#60ffffff"
        scale: activeFocus ? 1.08 : 1.0; Behavior on scale { NumberAnimation { duration: 120 } }
        focus: index === 0
        KeyNavigation.right: row.children[index + 1] || null
        KeyNavigation.left: row.children[index - 1] || null
        Keys.onReturnPressed: label.text = modelData + " selected"
        Keys.onEscapePressed: Qt.quit()
        Text { anchors.centerIn: parent; text: modelData; color: "white"; font.pixelSize: 36 }
      }
    }
  }
  Text { id: label; anchors.top: row.bottom; anchors.topMargin: 40; anchors.horizontalCenter: parent.horizontalCenter
         color: "white"; font.pixelSize: 32; text: "Use your remote" }
}
"""

app = QGuiApplication(sys.argv)
engine = QQmlApplicationEngine()
engine.loadData(QML)
if not engine.rootObjects():
    sys.exit(1)
sys.exit(app.exec())
'''


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="faction-sdk", description="Build apps for F4CTi0N OS")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="create a new add-on")
    p.add_argument("dir"); p.add_argument("--type", default="web", choices=mf.TYPES + ("customization",),
                                          help="app type, or 'customization' (theme + hook + provider starter)")
    p.add_argument("--id"); p.add_argument("--name"); p.add_argument("--github", metavar="OWNER/REPO")
    p = sub.add_parser("validate", help="check faction.json and files"); p.add_argument("path")
    p = sub.add_parser("build", help="build a .faction package"); p.add_argument("dir", nargs="?", default=".")
    p.add_argument("-o", "--out", default=None); p.add_argument("--latest-url", help="write latest.json pointing here")
    p = sub.add_parser("install", help="build and install on this device"); p.add_argument("path", nargs="?", default=".")
    a = ap.parse_args(argv)

    if a.cmd == "init":
        if a.github and not mf.REPO_RE.match(a.github):
            raise SystemExit("--github must be owner/repo")
        init(Path(a.dir), a.type, a.id, a.name, a.github)
    elif a.cmd == "validate":
        p = Path(a.path)
        m, errors, warnings = check_dir(p) if p.is_dir() else validate_package(p)
        for w in warnings:
            print(f"warning: {w}")
        for e in errors:
            print(f"error: {e}")
        if errors:
            return 1
        print(f"ok: {m.id} {m.version} ({m.kind}{': ' + m.type if m.type else ''})" if m else "ok")
    elif a.cmd == "build":
        root = Path(a.dir)
        pkg = build(root, Path(a.out) if a.out else root / "dist", a.latest_url)
        print(pkg)
    elif a.cmd == "install":
        p = Path(a.path)
        if p.is_dir():
            p = build(p, p / "dist")
        cmd = shutil.which("faction-pkg")
        argv2 = [cmd] if cmd else [sys.executable, "-m", "faction.pkg"]
        return subprocess.call(argv2 + ["install", "--yes", str(p)])
    return 0


if __name__ == "__main__":
    sys.exit(main())
