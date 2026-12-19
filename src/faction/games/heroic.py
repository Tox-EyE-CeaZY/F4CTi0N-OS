"""Heroic Games Launcher (Epic/legendary, GOG, Amazon/nile, sideloaded) installed games."""
from __future__ import annotations

import json
from pathlib import Path

HOME = Path.home()
FLATPAK_ID = "com.heroicgameslauncher.hgl"


def config_dirs(home: Path = HOME) -> list[tuple[Path, bool]]:
    return [(p, flat) for p, flat in (
        (home / ".config/heroic", False),
        (home / f".var/app/{FLATPAK_ID}/config/heroic", True)) if p.is_dir()]


def _read(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _store_meta(cfg: Path) -> dict[str, dict]:
    """app_name → {title, art_cover, art_square} from Heroic's store caches."""
    meta: dict[str, dict] = {}
    for f in list((cfg / "store_cache").glob("*.json")) + [cfg / "sideload_apps/library.json"]:
        for d in _walk(_read(f)):
            an = d.get("app_name") or d.get("appName")
            if an and d.get("title"):
                meta.setdefault(an, d)
    return meta


def scan(home: Path = HOME) -> list[dict]:
    out, seen = [], set()
    for cfg, flat in config_dirs(home):
        meta = _store_meta(cfg)
        installed: list[tuple[str, str, str]] = []  # (runner, app_name, path)
        leg = _read(cfg / "legendaryConfig/legendary/installed.json") or {}
        if isinstance(leg, dict):
            installed += [("legendary", k, v.get("install_path", "")) for k, v in leg.items() if isinstance(v, dict)]
        gog = _read(cfg / "gog_store/installed.json") or {}
        installed += [("gog", g.get("appName"), g.get("install_path", ""))
                      for g in (gog.get("installed", []) if isinstance(gog, dict) else []) if g.get("appName")]
        nile = _read(cfg / "nile_config/nile/installed.json") or []
        installed += [("nile", g.get("id"), g.get("path", "")) for g in nile if isinstance(g, dict) and g.get("id")]
        side = _read(cfg / "sideload_apps/library.json") or {}
        installed += [("sideload", g.get("app_name"), g.get("folder_name", ""))
                      for g in (side.get("games", []) if isinstance(side, dict) else [])
                      if g.get("app_name") and g.get("is_installed", True)]
        for runner, app, path in installed:
            gid = f"heroic:{runner}:{app}"
            if gid in seen:
                continue
            seen.add(gid)
            m = meta.get(app, {})
            title = m.get("title") or (leg.get(app, {}).get("title") if runner == "legendary" else None) \
                or (Path(path).name if path else app)
            img = m.get("art_square") or m.get("art_cover")
            out.append({
                "id": gid, "title": title,
                "subtitle": {"legendary": "Epic Games", "gog": "GOG", "nile": "Amazon Games",
                             "sideload": "Heroic"}[runner],
                "source": "heroic", "kind": "game",
                "heroic_runner": runner, "heroic_app": app, "heroic_flatpak": flat,
                "image": img if img and (img.startswith("http") or Path(img).is_file()) else None,
                "banner": m.get("art_cover") if (m.get("art_cover") or "").startswith("http") else None,
            })
    return out


def launch_argv(g: dict) -> list[str]:
    url = f"heroic://launch?appName={g['heroic_app']}&runner={g['heroic_runner']}"
    if g.get("heroic_flatpak"):
        return ["flatpak", "run", FLATPAK_ID, "--no-gui", url]
    return ["heroic", "--no-gui", url]
