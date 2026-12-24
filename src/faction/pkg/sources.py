"""Resolve install sources to a downloadable file, and talk to GitHub / latest.json.

Accepted sources:
  /local/path.faction | .zip | .flatpak | .flatpakref | .apk
  https://example.com/app.faction            (direct download)
  https://github.com/owner/repo[/...]      (latest release asset)
  github:owner/repo  |  owner/repo         (shorthand)
  faction://install?src=<any of the above>   (QR codes, browser links)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import manifest as mf, storage
from .detect import is_installable_name

USER_AGENT = "faction-pkg/1.0 (+https://github.com/faction-tv)"
GITHUB_API = "https://api.github.com"
MAX_DOWNLOAD = 2 * 1024**3
FALLBACK_ASSETS = ("*.faction", "*.zip", "*.flatpakref", "*.flatpak", "*.apk")

_GH_URL = re.compile(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/.*)?$")
_GH_SHORT = re.compile(r"^(?:github:)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")


class SourceError(RuntimeError):
    pass


@dataclass
class Release:
    version: str
    url: str
    asset_name: str
    sha256: str | None = None
    notes: str = ""
    origin: dict[str, Any] = field(default_factory=dict)  # update source to remember


# ---- HTTP (injectable for tests) -----------------------------------------

def _cache_file() -> Path:
    return storage.state_file("http-cache.json")


def http_get_json(url: str) -> Any:
    """GET JSON with ETag caching (GitHub 304s don't count against the rate limit)."""
    cache: dict = {}
    try:
        cache = json.loads(_cache_file().read_text())
    except (OSError, ValueError):
        pass
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    token = os.environ.get("FACTION_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and url.startswith(GITHUB_API):
        headers["Authorization"] = f"Bearer {token}"
    hit = cache.get(url)
    if hit and hit.get("etag"):
        headers["If-None-Match"] = hit["etag"]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(8 * 1024 * 1024)
            data = json.loads(body)
            etag = r.headers.get("ETag")
            if etag:
                cache[url] = {"etag": etag, "body": data, "at": int(time.time())}
                _save_cache(cache)
            return data
    except urllib.error.HTTPError as e:
        if e.code == 304 and hit:
            return hit["body"]
        if e.code == 404:
            raise SourceError(f"not found: {url}") from e
        if e.code == 403 and "rate limit" in (e.read(2000).decode("utf-8", "replace").lower()):
            raise SourceError("GitHub rate limit reached, try again later") from e
        raise SourceError(f"HTTP {e.code} for {url}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SourceError(f"network error: {e}") from e


def _save_cache(cache: dict) -> None:
    try:
        f = _cache_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        if len(cache) > 200:  # keep it small
            for k in sorted(cache, key=lambda k: cache[k].get("at", 0))[:-200]:
                cache.pop(k)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache))
        tmp.replace(f)
    except OSError:
        pass


def download(url: str, dest_dir: Path, name: str | None = None, sha256: str | None = None,
             progress: Callable[[int, str], None] | None = None) -> Path:
    if not url.startswith("https://"):
        raise SourceError("only https:// downloads are allowed")
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = name or Path(urllib.parse.urlparse(url).path).name or "download"
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    out = dest_dir / name
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"})
    h = hashlib.sha256()
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(out, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while chunk := r.read(256 * 1024):
                done += len(chunk)
                if done > MAX_DOWNLOAD:
                    raise SourceError("download too large")
                h.update(chunk)
                f.write(chunk)
                if progress and total:
                    progress(int(done * 100 / total), f"Downloading {name}")
    except (urllib.error.URLError, OSError) as e:
        out.unlink(missing_ok=True)
        raise SourceError(f"download failed: {e}") from e
    if sha256 and h.hexdigest().lower() != sha256.lower().removeprefix("sha256:"):
        out.unlink(missing_ok=True)
        raise SourceError("checksum mismatch, download rejected")
    return out


# ---- resolving ------------------------------------------------------------

def unwrap(source: str) -> str:
    s = source.strip()
    if s.startswith("faction://"):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(s).query)
        if not q.get("src"):
            raise SourceError("faction:// link has no src")
        s = q["src"][0].strip()
    return s


def github_repo(source: str) -> str | None:
    s = unwrap(source)
    m = _GH_URL.match(s)
    if m and not _is_direct_file(s):
        return f"{m.group(1)}/{m.group(2)}"
    if not s.startswith(("/", ".", "~")) and not os.path.exists(s):
        m = _GH_SHORT.match(s)
        if m:
            return f"{m.group(1)}/{m.group(2)}"
    return None


def _is_direct_file(url: str) -> bool:
    return is_installable_name(urllib.parse.urlparse(url).path)


def classify(source: str) -> tuple[str, str]:
    """('file'|'url'|'github', value)."""
    s = unwrap(source)
    if s.startswith("file://"):
        s = urllib.parse.unquote(urllib.parse.urlparse(s).path)
    if s.startswith(("http://", "https://")):
        repo = github_repo(s)
        if repo:
            return "github", repo
        return "url", s
    p = Path(s).expanduser()
    if p.exists():
        return "file", str(p)
    repo = github_repo(s)
    if repo:
        return "github", repo
    return "file", str(p)


def _newest_tagged(repo: str, tag_prefix: str, get_json) -> dict:
    """Newest published release whose tag starts with tag_prefix, e.g. "equalizer-v": lets one repo
    (the OS repo's addons/src) publish several add-ons, each with its own version line."""
    rels = get_json(f"{GITHUB_API}/repos/{repo}/releases?per_page=100")
    best, best_v = None, None
    for r in rels if isinstance(rels, list) else []:
        tag = (r.get("tag_name") or "") if isinstance(r, dict) else ""
        if not tag.startswith(tag_prefix) or r.get("draft") or r.get("prerelease"):
            continue
        v = mf.parse_version(tag[len(tag_prefix):])
        if v is not None and (best_v is None or v > best_v):
            best, best_v = r, v
    if best is None:
        raise SourceError(f"{repo} has no published {tag_prefix}* release")
    return best


def github_latest(repo: str, asset: str | None = None,
                  get_json: Callable[[str], Any] | None = None,
                  tag_prefix: str | None = None) -> Release:
    get_json = get_json or http_get_json
    if tag_prefix:
        rel = _newest_tagged(repo, tag_prefix, get_json)
    else:
        rel = get_json(f"{GITHUB_API}/repos/{repo}/releases/latest")
    if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
        raise SourceError(f"{repo} has no published release")
    assets = rel.get("assets") or []
    patterns = (asset,) if asset else FALLBACK_ASSETS
    for pat in patterns:
        for a in assets:
            if mf.asset_matches(a.get("name", ""), pat):
                digest = a.get("digest") or ""
                tag = rel.get("tag_name") or ""
                if tag_prefix:
                    tag = tag[len(tag_prefix):]
                return Release(
                    version=tag.lstrip("vV") or "0",
                    url=a["browser_download_url"], asset_name=a["name"],
                    sha256=digest.removeprefix("sha256:") if digest.startswith("sha256:") else None,
                    notes=(rel.get("body") or "")[:2000],
                    origin={"type": "github", "repo": repo, **({"asset": asset} if asset else {}),
                            **({"tag_prefix": tag_prefix} if tag_prefix else {})},
                )
    raise SourceError(f"{repo}'s latest release has no installable file ({', '.join(patterns)})")


def url_latest(url: str, get_json: Callable[[str], Any] | None = None) -> Release:
    data = (get_json or http_get_json)(url)
    if not isinstance(data, dict) or not data.get("version") or not data.get("url"):
        raise SourceError("latest.json must contain version and url")
    return Release(version=str(data["version"]), url=data["url"],
                   asset_name=Path(urllib.parse.urlparse(data["url"]).path).name,
                   sha256=data.get("sha256"), notes=str(data.get("notes", ""))[:2000],
                   origin={"type": "url", "url": url})


def latest_for(update: dict[str, Any], get_json=None) -> Release:
    t = update.get("type")
    if t == "github":
        return github_latest(update["repo"], update.get("asset"), get_json, update.get("tag_prefix"))
    if t == "url":
        return url_latest(update["url"], get_json)
    raise SourceError("no update source")


def downloads_dir() -> Path:
    d = storage.cache_dir() / "downloads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cached_dir(url: str, cache: bool) -> Path:
    if not cache:
        return Path(tempfile.mkdtemp(dir=downloads_dir()))
    d = downloads_dir() / hashlib.sha1(url.encode()).hexdigest()[:16]
    d.mkdir(parents=True, exist_ok=True)
    return d


def _reuse(d: Path, name: str | None) -> Path | None:
    """A download from the last hour (Inspect then Install) is reused."""
    files = [f for f in d.iterdir() if f.is_file() and (not name or f.name == name)] if d.is_dir() else []
    if files and time.time() - files[0].stat().st_mtime < 3600:
        return files[0]
    return None


def fetch(source: str, progress=None, get_json=None, downloader=None,
          cache: bool = False, tag_prefix: str | None = None) -> tuple[Path, dict | None, bool]:
    """Turn a source into a local file. Returns (path, origin, is_temp).

    origin = update source learned from a GitHub install (+ "version"), else None.
    """
    downloader = downloader or download
    kind, value = classify(source)
    if kind == "file":
        p = Path(value)
        if not p.is_file():
            raise SourceError(f"file not found: {p}")
        return p, None, p.parent.parent == storage.incoming_dir()
    if kind == "github":
        rel = github_latest(value, None, get_json, tag_prefix)
        origin = dict(rel.origin, version=rel.version)
        d = _cached_dir(rel.url, cache)
        hit = _reuse(d, re.sub(r"[^A-Za-z0-9._-]", "_", rel.asset_name)) if cache else None
        return hit or downloader(rel.url, d, rel.asset_name, rel.sha256, progress), origin, True
    if value.startswith("http://"):
        raise SourceError("only https:// downloads are allowed")
    d = _cached_dir(value, cache)
    hit = _reuse(d, None) if cache else None
    return hit or downloader(value, d, None, None, progress), None, True


def cleanup(path: Path) -> None:
    """Remove temp downloads and files a profile dropped into the incoming folder."""
    try:
        for base in (downloads_dir(), storage.incoming_dir()):
            if path.parent.parent == base:
                shutil.rmtree(path.parent, ignore_errors=True)
    except OSError:
        pass
