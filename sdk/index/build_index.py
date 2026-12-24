#!/usr/bin/env python3
"""Build addons/index.json (the official add-on catalog) from addons/entries/*.json.

Each entry is a small JSON file submitted by pull request:
  {"id": "io.github.alice.tubeviewer", "repo": "alice/tubeviewer", "name": "Tube Viewer",
   "summary": "Lean-back YouTube", "category": "video", "author": "alice",
   "asset": "*.faction" (optional), "icon": "https://…/icon.png" (optional)}

With --fetch (CI), the latest GitHub release of each repo is downloaded and its faction.json
read, so version, kinds, customizations and risk come from the real package, never from
the entry. Entries whose package is missing or invalid fail the build.

Usage: build_index.py ADDONS_DIR [--fetch] [--out index.json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2] / "src"))

from faction.pkg import detect, manifest as mf, risk, sources  # noqa: E402

ENTRY_KEYS = {"id", "repo", "name", "summary", "category", "author", "asset", "icon", "banner", "homepage",
              "tag_prefix"}


def check_entry(e: dict, fname: str) -> list[str]:
    errs = []
    if not isinstance(e.get("id"), str) or not mf.ID_RE.match(e["id"]):
        errs.append("id must be reverse-DNS")
    elif Path(fname).stem != e["id"]:
        errs.append(f"file must be named {e['id']}.json")
    if not isinstance(e.get("repo"), str) or not mf.REPO_RE.match(e["repo"]):
        errs.append("repo must be owner/name")
    if not isinstance(e.get("name"), str) or not e["name"].strip():
        errs.append("name required")
    if not isinstance(e.get("summary"), str) or not 5 <= len(e["summary"]) <= 140:
        errs.append("summary required (5-140 chars)")
    if e.get("category", "other") not in mf.CATEGORIES:
        errs.append(f"category must be one of {', '.join(mf.CATEGORIES)}")
    for k in ("icon", "banner", "homepage"):
        if k in e and not str(e[k]).startswith("https://"):
            errs.append(f"{k} must be an https:// URL")
    if "tag_prefix" in e and not (isinstance(e["tag_prefix"], str) and mf.TAG_PREFIX_RE.match(e["tag_prefix"])):
        errs.append("tag_prefix must look like 'myaddon-v' (releases tagged myaddon-v1.2.0)")
    extra = set(e) - ENTRY_KEYS
    if extra:
        errs.append(f"unknown keys: {', '.join(sorted(extra))}")
    return errs


def from_release(e: dict) -> dict:
    rel = sources.github_latest(e["repo"], e.get("asset"), tag_prefix=e.get("tag_prefix"))
    with tempfile.TemporaryDirectory() as td:
        f = sources.download(rel.url, Path(td), rel.asset_name, rel.sha256)
        if detect.kind_of(f) == "faction":
            with zipfile.ZipFile(f) as zf:
                m = detect.read_faction_manifest(zf)
        else:
            cands = [c for c in detect.scan_zip(f) if c.manifest and not c.errors]
            if not cands:
                raise ValueError("release asset has no faction.json")
            m = cands[0].manifest
    if m.id != e["id"]:
        raise ValueError(f"package id {m.id} != entry id {e['id']}")
    a = risk.assess(m, official=True)
    return {"version": m.version, "kinds": m.kind.split("+"), "type": m.type,
            "customizations": sorted({c["type"] for c in m.customizations}),
            "risk": a["risk"], "warnings": a["warnings"], "description": m.description,
            "input": m.input}


def build(root: Path, fetch: bool) -> tuple[dict, list[str]]:
    addons, problems = [], []
    for f in sorted((root / "entries").glob("*.json")):
        try:
            e = json.loads(f.read_text())
        except ValueError as ex:
            problems.append(f"{f.name}: invalid JSON ({ex})")
            continue
        errs = check_entry(e, f.name)
        if errs:
            problems += [f"{f.name}: {x}" for x in errs]
            continue
        item = {k: e[k] for k in ENTRY_KEYS if k in e}
        item.setdefault("category", "other")
        if fetch:
            try:
                item.update(from_release(e))
            except Exception as ex:  # noqa: BLE001
                problems.append(f"{f.name}: {ex}")
                continue
        addons.append(item)
    ids = [a["id"] for a in addons]
    for dup in {i for i in ids if ids.count(i) > 1}:
        problems.append(f"duplicate id {dup}")
    index = {"version": 1, "name": "Official add-ons",
             "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "addons": addons}
    return index, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("addons_dir")
    ap.add_argument("--fetch", action="store_true", help="read each repo's latest release (CI)")
    ap.add_argument("--out")
    ap.add_argument("--check", action="store_true", help="validate only (pull requests)")
    a = ap.parse_args()
    index, problems = build(Path(a.addons_dir), a.fetch)
    for p in problems:
        print(f"error: {p}", file=sys.stderr)
    if problems:
        return 1
    if not a.check:
        out = Path(a.out) if a.out else Path(a.addons_dir) / "index.json"
        out.write_text(json.dumps(index, indent=2) + "\n")
        print(f"{out}: {len(index['addons'])} add-ons")
    return 0


if __name__ == "__main__":
    sys.exit(main())
