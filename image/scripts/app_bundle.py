#!/usr/bin/env python3
"""Faction app bundle: ship F4CTi0N's own code without rebuilding the OS image.

The OS image (image/Containerfile) carries everything. The app bundle carries only the parts
that change often and need no root setup: the Python package, the QML shell, the SDK, launcher
scripts and the browser/YouTube launchers. Devices merge it over /usr with systemd-sysext
(see image/files/usr/libexec/faction-app/faction-app), so an update is a small download and a
restart of Faction, not a new image and a reboot.

Every other file the image build produces (systemd units, udev rules, D-Bus and polkit policy,
/etc, packages, configure.sh) is "base". Its hash is the bundle's *fingerprint*: a device only
takes a bundle whose fingerprint equals its own image's, so a bundle never runs on an OS it
wasn't built for. A change to any base file therefore needs a new OS image.

  app_bundle.py info                      -> JSON {seq, commit, fingerprint}
  app_bundle.py build --out DIR --source OWNER/REPO
                                          -> DIR/faction-app-<seq>.tar.gz + DIR/manifest.json
  app_bundle.py sign DIR/manifest.json    -> DIR/manifest.json.sig (Ed25519 key in env
                                             FACTION_APP_SIGNING_KEY, PEM)

Devices only take a manifest signed by the key whose public half is in the image
(image/files/usr/lib/faction-app/signing.pub). The manifest holds the bundle's SHA-256, so the
signature covers the bundle too.

seq = number of commits on the branch (squash merges keep it increasing). Both the image and
the bundle record it, so a device never lets an older bundle shadow a newer image.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# Paths (relative to /) a bundle may carry. Keep in sync with ALLOWED in faction-app.
APP_PREFIXES = (
    "usr/lib/faction/python/faction/",
    "usr/share/faction/",
    "usr/bin/faction-",
    "usr/libexec/faction/",
)
# Written per image build (CI), never by a bundle.
GENERATED = {
    "usr/share/faction/version",
    "usr/share/faction/changelog.json",
    "usr/share/faction/browser/chrome-update-url",
}
SKIP_PARTS = {"__pycache__", ".pytest_cache"}


def is_app(rel: str) -> bool:
    return rel not in GENERATED and rel.startswith(APP_PREFIXES)


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def _copytree(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, dirs_exist_ok=True, symlinks=True,
                    ignore=shutil.ignore_patterns(*SKIP_PARTS, "*.pyc"))


def stage(root: Path) -> None:
    """Lay out the files the Containerfile adds to the image, the same way it does."""
    _copytree(REPO / "image/files", root)
    py = root / "usr/lib/faction/python/faction"
    _copytree(REPO / "src/faction", py)
    _copytree(REPO / "shell", root / "usr/share/faction/shell")
    _copytree(REPO / "sdk", root / "usr/share/faction/sdk")
    subprocess.run(["bash", str(REPO / "browser/install.sh"), str(root)], check=True,
                   stdout=subprocess.DEVNULL)
    # configure.sh: chmod +x /usr/bin/faction-* /usr/libexec/faction/*
    for pattern in ("usr/bin/faction-*", "usr/libexec/faction/*"):
        for p in root.glob(pattern):
            if p.is_file() and not p.is_symlink():
                p.chmod(0o755)


def walk(root: Path):
    """(relative path, Path) for every file and symlink under root, sorted."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_PARTS)
        for f in filenames:
            p = Path(dirpath) / f
            out.append((p.relative_to(root).as_posix(), p))
    return sorted(out)


def _entry_hash(rel: str, p: Path) -> str:
    h = hashlib.sha256()
    st = p.lstat()
    if stat.S_ISLNK(st.st_mode):
        h.update(b"L" + os.readlink(p).encode())
    else:
        h.update(b"F%o" % (st.st_mode & 0o111 and 0o755 or 0o644))
        h.update(p.read_bytes())
    return f"{rel}\0{h.hexdigest()}\n"


def fingerprint(root: Path) -> str:
    """Hash of every base input: staged non-app files plus the image recipe."""
    h = hashlib.sha256()
    for rel, p in walk(root):
        if not is_app(rel) and rel not in GENERATED:
            h.update(_entry_hash(rel, p).encode())
    recipe = [("Containerfile", REPO / "image/Containerfile")]
    # This builder isn't part of the image; what it changes shows up in the staged files.
    recipe += [(f"scripts/{rel}", p) for rel, p in walk(REPO / "image/scripts")
               if rel != "app_bundle.py"]
    for rel, p in recipe:
        h.update(_entry_hash("@image/" + rel, p).encode())
    return h.hexdigest()[:32]


def info() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stage(root)
        return {"seq": int(_git("rev-list", "--count", "HEAD")), "commit": _git("rev-parse", "HEAD"),
                "fingerprint": fingerprint(root)}


def build(out: Path, source: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stage(root)
        meta = {"seq": int(_git("rev-list", "--count", "HEAD")), "commit": _git("rev-parse", "HEAD"),
                "fingerprint": fingerprint(root)}
        name = f"faction-app-{meta['seq']}.tar.gz"
        files = [(rel, p) for rel, p in walk(root) if is_app(rel)]
        links = [rel for rel, p in files if p.is_symlink()]
        if links:
            raise SystemExit(f"bundles can't carry symlinks: {links}")
        with tarfile.open(out / name, "w:gz", compresslevel=9) as tf:
            for rel, p in files:
                ti = tf.gettarinfo(str(p), arcname=rel)
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = "root"
                ti.mode = 0o755 if p.stat().st_mode & 0o111 else 0o644
                with p.open("rb") as fh:
                    tf.addfile(ti, fh)
    data = (out / name).read_bytes()
    manifest = {
        "format": 1,
        **meta,
        "file": name,
        "url": f"https://github.com/{source}/releases/download/faction-app/{name}",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "files": len(files),
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


def sign(manifest: Path, key_pem: bytes) -> Path:
    import base64
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    key = load_pem_private_key(key_pem, password=None)
    sig = manifest.with_name(manifest.name + ".sig")
    sig.write_text(base64.b64encode(key.sign(manifest.read_bytes())).decode() + "\n")
    return sig


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    b = sub.add_parser("build")
    b.add_argument("--out", required=True, type=Path)
    b.add_argument("--source", required=True, help="OWNER/REPO the release lives in")
    sg = sub.add_parser("sign")
    sg.add_argument("manifest", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "sign":
        key = os.environ.get("FACTION_APP_SIGNING_KEY", "").encode()
        if not key.strip():
            raise SystemExit("FACTION_APP_SIGNING_KEY is not set: refusing to publish unsigned")
        print(sign(a.manifest, key))
        return 0
    res = info() if a.cmd == "info" else build(a.out, a.source)
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
