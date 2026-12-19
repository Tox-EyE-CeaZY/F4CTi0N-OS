#!/usr/bin/env python3
"""Provider: 'Continue your anime' row from your MyAnimeList 'watching' list.

`mal_rows.py rows` / `mal_rows.py search <q>` → {"rows":[{"title","items":[...]}]} on stdout.
Each item opens a search for the next episode in the browser; swap the action for your
preferred service (that choice is up to you as the add-on author).
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.myanimelist.net/v2"
data_dir = Path(os.environ.get("FACTION_APP_DATA", "."))


def main():
    try:
        token = json.loads((data_dir / "mal.json").read_text())["access_token"]
    except (OSError, ValueError, KeyError):
        print(json.dumps({"rows": []}))
        return
    url = f"{API}/users/@me/animelist?" + urllib.parse.urlencode(
        {"status": "watching", "fields": "list_status,main_picture", "limit": 30, "sort": "list_updated_at"})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=6) as r:
        data = json.load(r)
    q = sys.argv[2].lower() if len(sys.argv) > 2 and sys.argv[1] == "search" else None
    items = []
    for d in data.get("data", []):
        node, st = d["node"], d.get("list_status", {})
        if q and q not in node["title"].lower():
            continue
        nxt = st.get("num_episodes_watched", 0) + 1
        items.append({"title": node["title"], "subtitle": f"Episode {nxt}",
                      "image": (node.get("main_picture") or {}).get("large"),
                      "action": {"type": "url", "url": "https://www.google.com/search?" +
                                 urllib.parse.urlencode({"q": f"{node['title']} episode {nxt}"})}})
    print(json.dumps({"rows": [{"title": "Continue your anime", "items": items}] if items else []}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print(json.dumps({"rows": []}))
