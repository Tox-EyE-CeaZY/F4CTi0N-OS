"""Turn Jellyfin items into shell-ready Home rows/cards.

Card shape (shared with games so the shell renders both the same way):
{"id", "title", "subtitle", "image", "banner", "progress": 0..1, "kind", "source": "jellyfin",
 "action": {"type": "jellyfin", "item_id", "server", "browse": bool}}
"""
from __future__ import annotations

from .client import JellyfinClient, JellyfinError, TICKS_PER_SECOND

PLAYABLE = {"Movie", "Episode", "Video", "MusicVideo", "Audio", "TvChannel", "Recording"}


def subtitle(item: dict) -> str:
    t = item.get("Type")
    if t == "Episode":
        s, e = item.get("ParentIndexNumber"), item.get("IndexNumber")
        se = f"S{s}:E{e}" if s is not None and e is not None else ""
        return " · ".join(x for x in (item.get("SeriesName"), se) if x)
    if t == "Audio":
        return " · ".join((item.get("Artists") or [])[:1] + [item.get("Album") or ""]).strip(" ·")
    if item.get("ProductionYear"):
        return str(item["ProductionYear"])
    return ""


def progress(item: dict) -> float:
    ud = item.get("UserData") or {}
    if ud.get("PlayedPercentage") is not None:
        return max(0.0, min(1.0, ud["PlayedPercentage"] / 100))
    total = item.get("RunTimeTicks") or 0
    pos = ud.get("PlaybackPositionTicks") or 0
    return max(0.0, min(1.0, pos / total)) if total else 0.0


def card(c: JellyfinClient, server_id: str, item: dict, wide: bool = False) -> dict:
    t = item.get("Type", "")
    image = (c.image_url(item, "Thumb", 640) or c.image_url(item, "Backdrop", 640)) if wide else None
    image = image or c.image_url(item, "Primary", 400)
    action = {"type": "jellyfin", "item_id": item["Id"], "server": server_id,
              "browse": t not in PLAYABLE}
    return {
        "id": f"jellyfin:{server_id}:{item['Id']}",
        "title": item.get("Name", ""),
        "subtitle": subtitle(item),
        "overview": item.get("Overview", ""),
        "image": image,
        "banner": c.image_url(item, "Backdrop", 1920),
        "progress": progress(item),
        "runtime_s": (item.get("RunTimeTicks") or 0) / TICKS_PER_SECOND,
        "kind": t.lower(),
        "source": "jellyfin",
        "action": action,
    }


def home_rows(c: JellyfinClient, server_id: str, server_name: str = "Jellyfin",
              latest_per_view: int = 16) -> list[dict]:
    """Rows for Home: Continue Watching, Next Up, then 'Latest in <library>' per library.

    Each row: {"id", "title", "style": "wide"|"poster", "items": [...]}. Failing sections are
    skipped so one bad endpoint never empties the Home screen.
    """
    rows: list[dict] = []

    def add(row_id, title, items, style):
        cards = [card(c, server_id, i, wide=style == "wide") for i in items if i.get("Id")]
        if cards:
            rows.append({"id": row_id, "title": title, "style": style, "items": cards})

    seen: set[str] = set()
    try:
        res = c.resume()
        seen.update(i["Id"] for i in res if i.get("Id"))
        add("jellyfin.resume", "Continue Watching", res, "wide")
    except JellyfinError:
        pass
    try:
        nu = [i for i in c.next_up() if i.get("Id") not in seen]
        add("jellyfin.nextup", "Next Up", nu, "wide")
    except JellyfinError:
        pass
    try:
        views = c.views()
    except JellyfinError:
        views = []
    for v in views:
        if v.get("CollectionType") in ("playlists", "livetv", "boxsets"):
            continue
        try:
            add(f"jellyfin.latest.{v['Id']}", f"Latest in {v.get('Name', server_name)}",
                c.latest(v["Id"], latest_per_view),
                "poster" if v.get("CollectionType") in ("movies", "tvshows") else "wide")
        except JellyfinError:
            continue
    return rows
