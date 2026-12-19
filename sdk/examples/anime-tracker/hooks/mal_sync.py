#!/usr/bin/env python3
"""Hook: on media.finished, mark the episode watched on MyAnimeList (API v2).

Input (stdin): {"event":"media.finished","data":{"title":..., "series"?:..., "episode"?:int}}
Needs a MyAnimeList OAuth access token in $FACTION_APP_DATA/mal.json: {"access_token": "..."}
(the app's settings page explains how to get one). Does nothing without a token.
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.myanimelist.net/v2"
data_dir = Path(os.environ.get("FACTION_APP_DATA", "."))


def call(method, url, token, body=None):
    req = urllib.request.Request(url, method=method, headers={"Authorization": f"Bearer {token}"})
    if body is not None:
        req.data = urllib.parse.urlencode(body).encode()
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.load(r)


def guess(data):
    series, ep = data.get("series"), data.get("episode")
    if series and ep:
        return series, int(ep)
    m = re.search(r"^(.*?)[\s._-]+(?:-\s*)?(?:E|EP|Episode\s*)?(\d{1,4})\b", data.get("title", ""), re.I)
    return (m.group(1).strip(" .-_"), int(m.group(2))) if m else (None, None)


def main():
    msg = json.load(sys.stdin)
    try:
        token = json.loads((data_dir / "mal.json").read_text())["access_token"]
    except (OSError, ValueError, KeyError):
        return
    series, ep = guess(msg.get("data", {}))
    if not series:
        return
    found = call("GET", f"{API}/anime?" + urllib.parse.urlencode({"q": series[:64], "limit": 1}), token)
    if not found.get("data"):
        return
    anime_id = found["data"][0]["node"]["id"]
    call("PATCH", f"{API}/anime/{anime_id}/my_list_status", token,
         {"status": "watching", "num_watched_episodes": ep})


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # never break the TV over a sync failure
        print(f"mal_sync: {e}", file=sys.stderr)
