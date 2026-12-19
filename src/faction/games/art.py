"""Automatic cover art + icons for every library entry (detected or user-added).

Resolution order per slot (cover 600x900, banner 16:9 hero, icon square, logo):
 1. art the launcher already ships locally (Steam librarycache, Lutris, .desktop icon)
 2. cached download in ~/.local/share/faction/art/
 3. online (only in fetch(), never during scan): Steam CDN by appid, then SteamGridDB by title
    (SteamGridDB needs a free API key in settings 'art.steamgriddb_key')
 4. generated SVG fallback: per-title gradient + monogram + the app icon, so nothing is ever blank
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from ..common import paths, settings

STEAM_CDN = "https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/{name}"
STEAM_FILES = {"image": "library_600x900.jpg", "banner": "library_hero.jpg", "logo": "logo.png"}
SGDB = "https://www.steamgriddb.com/api/v2"
SGDB_SLOTS = {"image": ("grids", {"dimensions": "600x900"}), "banner": ("heroes", {}),
              "logo": ("logos", {}), "icon": ("icons", {})}
SLOTS = ("image", "banner", "icon", "logo")

# fetcher(url, headers) -> bytes | None
Fetcher = Callable[[str, dict], "bytes | None"]


def art_dir() -> Path:
    return paths.DATA / "art"


def _key(entry_id: str) -> str:
    return hashlib.sha1(entry_id.encode()).hexdigest()[:16]


def cached(entry_id: str, slot: str) -> str | None:
    d = art_dir()
    for ext in (".jpg", ".png", ".webp"):
        p = d / f"{_key(entry_id)}-{slot}{ext}"
        if p.is_file():
            return str(p)
    return None


# ---------- generated fallback ----------
def _palette(title: str) -> tuple[str, str]:
    h = int(hashlib.md5(title.encode()).hexdigest()[:6], 16)
    hue = h % 360
    return f"hsl({hue},65%,42%)", f"hsl({(hue + 40) % 360},70%,18%)"


def _icon_data_uri(icon: str | None) -> str | None:
    if not icon or not icon.lower().endswith(".png"):
        return None  # QtSvg can't nest SVG images reliably; PNG only
    try:
        return "data:image/png;base64," + base64.b64encode(Path(icon).read_bytes()).decode()
    except OSError:
        return None


def _monogram(title: str) -> str:
    words = [w for w in title.replace("-", " ").split() if w[:1].isalnum()]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def generate_svg(title: str, w: int, h: int, icon: str | None = None, with_title: bool = True) -> str:
    c1, c2 = _palette(title)
    t = html.escape(title)
    s = min(w, h)
    uri = _icon_data_uri(icon)
    if uri:
        isz = int(s * 0.42)
        center = f'<image x="{(w - isz) // 2}" y="{int(h * 0.42 - isz / 2)}" width="{isz}" height="{isz}" href="{uri}" xlink:href="{uri}"/>'
    else:
        center = (f'<text x="{w // 2}" y="{int(h * 0.42 + s * 0.12)}" font-size="{int(s * 0.34)}" '
                  f'font-family="Inter, sans-serif" font-weight="700" fill="#fff" fill-opacity="0.92" '
                  f'text-anchor="middle">{html.escape(_monogram(title))}</text>')
    label = ""
    if with_title:
        fs = max(24, int(w / max(10, len(title) + 2) * 1.6))
        fs = min(fs, int(s * 0.09))
        label = (f'<text x="{w // 2}" y="{int(h * 0.82)}" font-size="{fs}" font-family="Inter, sans-serif" '
                 f'font-weight="600" fill="#fff" text-anchor="middle">{t}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{w}" height="{h}" viewBox="0 0 {w} {h}"><!-- faction-generated -->'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient>'
            f'<radialGradient id="r" cx="0.3" cy="0.2" r="0.9"><stop offset="0" stop-color="#fff" stop-opacity="0.18"/>'
            f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>'
            f'<rect width="{w}" height="{h}" fill="url(#g)"/><rect width="{w}" height="{h}" fill="url(#r)"/>'
            f'{center}{label}</svg>')


def generated(entry: dict, slot: str) -> str:
    d = art_dir()
    d.mkdir(parents=True, exist_ok=True)
    icon = entry.get("icon") if entry.get("icon") and not str(entry.get("icon")).startswith("http") else None
    w, h, label = {"image": (600, 900, True), "banner": (1920, 1080, True),
                   "icon": (512, 512, False)}[slot]
    p = d / f"{_key(entry['id'])}-{slot}.gen.svg"
    svg = generate_svg(entry.get("title", "?"), w, h, icon, label)
    try:
        if not p.is_file() or p.read_text() != svg:
            p.write_text(svg)
    except OSError:
        pass
    return str(p)


# ---------- apply (fast, offline; used by scan) ----------
def apply(entry: dict) -> dict:
    """Fill image/banner/icon/logo from local + cache, then generated fallback. Never touches network."""
    e = entry
    if not e.get("icon") and e.get("source") in ("desktop", "flatpak", "custom") and e.get("image") \
            and not e.get("custom_image"):
        # .desktop scanners put the app icon in 'image'; it's an icon, not a cover
        e["icon"] = e.pop("image")
    for slot in SLOTS:
        if not e.get(slot):
            c = cached(e["id"], slot)
            if c:
                e[slot] = c
    for slot in ("image", "banner", "icon"):
        if not e.get(slot):
            e[slot] = generated(e, slot)
            e.setdefault("art_generated", []).append(slot)
    return e


# ---------- fetch (network; call from a background worker) ----------
def default_fetch(url: str, headers: dict) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "F4CTi0N/1.0", **headers})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read() if r.status == 200 else None
    except (OSError, ValueError):
        return None


def _save(entry_id: str, slot: str, data: bytes, url: str) -> str:
    ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".png" if data[:4] == b"\x89PNG" else ".jpg"
    d = art_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{_key(entry_id)}-{slot}{'.jpg' if ext == '.jpeg' else ext}"
    p.write_bytes(data)
    return str(p)


def _sgdb(fetch: Fetcher, key: str, path: str, params: dict | None = None):
    url = f"{SGDB}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    raw = fetch(url, {"Authorization": f"Bearer {key}"})
    try:
        d = json.loads(raw) if raw else None
    except ValueError:
        return None
    return d.get("data") if isinstance(d, dict) and d.get("success") else None


def fetch(entry: dict, fetcher: Fetcher | None = None, sgdb_key: str | None = None) -> list[str]:
    """Download missing art for one entry into the cache. Returns slots filled."""
    cfg = settings.load()
    if not cfg.get("art.online", True):
        return []
    f = fetcher or default_fetch
    key = sgdb_key if sgdb_key is not None else cfg.get("art.steamgriddb_key")
    need = [s for s in SLOTS if not _real(entry.get(s)) and not cached(entry["id"], s)]
    got = []
    appid = entry.get("steam_appid")
    if appid:
        for slot in [s for s in need if s in STEAM_FILES]:
            url = STEAM_CDN.format(appid=appid, name=STEAM_FILES[slot])
            data = f(url, {})
            if data:
                _save(entry["id"], slot, data, url)
                got.append(slot)
    need = [s for s in need if s not in got]
    if key and need:
        gid = None
        if appid:
            g = _sgdb(f, key, f"games/steam/{appid}")
            gid = g.get("id") if isinstance(g, dict) else None
        if gid is None:
            hits = _sgdb(f, key, "search/autocomplete/" + urllib.parse.quote(entry.get("title", "")))
            gid = hits[0]["id"] if hits else None
        if gid is not None:
            for slot in need:
                kind, params = SGDB_SLOTS[slot]
                assets = _sgdb(f, key, f"{kind}/game/{gid}", params or None)
                if assets:
                    url = assets[0].get("url")
                    data = f(url, {}) if url else None
                    if data:
                        _save(entry["id"], slot, data, url)
                        got.append(slot)
    return got


def _real(v) -> bool:
    return bool(v) and not str(v).endswith(".gen.svg")
