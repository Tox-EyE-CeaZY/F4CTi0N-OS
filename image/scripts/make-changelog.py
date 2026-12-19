#!/usr/bin/env python3
"""Build /usr/share/faction/changelog.json for an image (docs/ARCHITECTURE.md §10).

make-changelog.py VERSION [PREV_REVISION] > changelog.json
Entries: CHANGELOG.md "Unreleased" lines, plus commit subjects since PREV_REVISION
(skipping ci/test/chore/docs/merge commits). Older entries are kept from the previous
changelog.json if it is passed via --previous FILE.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
from pathlib import Path

TYPES = ("new", "improved", "fixed")
SKIP = re.compile(r"^(ci|test|tests|chore|docs|build|style|refactor)(\(.*\))?:|^Merge ", re.I)
PREFIX = re.compile(r"^(feat|new|add)(\(.*\))?:\s*|^(fix|fixed)(\(.*\))?:\s*|^(perf|improve|improved)(\(.*\))?:\s*", re.I)


def unreleased(md: str) -> list[dict]:
    m = re.search(r"^## Unreleased\s*$(.*?)(?=^## |\Z)", md, re.S | re.M)
    items = []
    for line in (m.group(1) if m else "").splitlines():
        line = line.strip()
        if not line.startswith("- "):
            continue
        text = line[2:].strip()
        kind = "new"
        mm = re.match(r"(new|improved|fixed):\s*(.*)", text, re.I)
        if mm:
            kind, text = mm.group(1).lower(), mm.group(2)
        items.append({"type": kind, "text": text})
    return items


def commit_type(subject: str) -> tuple[str, str]:
    s = subject.strip()
    low = s.lower()
    if low.startswith(("fix", "fixed")):
        kind = "fixed"
    elif low.startswith(("perf", "improve")):
        kind = "improved"
    else:
        kind = "new"
    return kind, PREFIX.sub("", s)


def commits_since(rev: str | None) -> list[dict]:
    if not rev:
        return []
    try:
        out = subprocess.run(["git", "log", "--no-merges", "--format=%s", f"{rev}..HEAD"],
                             capture_output=True, text=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError):
        return []
    items = []
    for s in out.splitlines():
        if not s.strip() or SKIP.search(s):
            continue
        kind, text = commit_type(s)
        items.append({"type": kind, "text": text})
    return items


def build(version: str, md: str, prev_rev: str | None, previous: list[dict]) -> list[dict]:
    items = unreleased(md)
    seen = {i["text"].lower() for i in items}
    for c in commits_since(prev_rev):
        if c["text"].lower() not in seen:
            items.append(c)
            seen.add(c["text"].lower())
    entry = {"version": version, "date": dt.date.today().isoformat(), "items": items}
    hist = [e for e in previous if e.get("version") != version]
    return ([entry] + hist)[:50]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("prev_revision", nargs="?")
    ap.add_argument("--changelog-md", default="CHANGELOG.md")
    ap.add_argument("--previous")
    a = ap.parse_args()
    md = Path(a.changelog_md).read_text() if Path(a.changelog_md).exists() else ""
    prev = []
    if a.previous:
        try:
            prev = json.loads(Path(a.previous).read_text())
        except (OSError, ValueError):
            prev = []
    print(json.dumps(build(a.version, md, a.prev_revision, prev), indent=1))


if __name__ == "__main__":
    main()
