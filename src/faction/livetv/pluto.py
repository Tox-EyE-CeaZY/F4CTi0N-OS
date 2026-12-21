"""Pluto TV client (stdlib only): the same anonymous endpoints pluto.tv's own web player uses.

No account and no ad blocking: streams come from Pluto's stitcher with its ads in them.
Flow: boot (session JWT + stitcher host/params) -> channels + categories -> timelines (guide).
Everything here is blocking; the shell calls it from a worker thread.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Callable

BOOT_URL = "https://boot.pluto.tv/v4/start"
API = "https://service-channels.clusters.pluto.tv/v2/guide"
DEFAULT_STITCHER = "https://cfd-v4-service-channel-stitcher-use1-1.prd.pluto.tv"
WEB_URL = "https://pluto.tv/live-tv"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
HEADERS = {"accept": "*/*", "accept-language": "en-US,en;q=0.9", "origin": "https://pluto.tv",
           "referer": "https://pluto.tv/", "user-agent": UA}
BOOT_PARAMS = {
    "appName": "web",
    "appVersion": "9.20.0",
    # keeps ad-identity tokens out of the JWT: without it the stream URL passes ffmpeg's (mpv's)
    # 4096-char URL limit, the JWT gets cut and the stitcher answers 401
    "isClientDNT": "true",
    "deviceVersion": "122.0.0",
    "deviceModel": "web",
    "deviceMake": "chrome",
    "deviceType": "web",
    "clientModelNumber": "1.0.0",
    "serverSideAds": "false",
    "drmCapabilities": "",
    "blockingMode": "",
}
SESSION_TTL_S = 3 * 3600          # Pluto's JWT lasts longer; re-boot well before it expires
TIMELINE_BATCH = 100              # channelIds per timelines request

# transport(url, headers) -> (status, body)
Transport = Callable[[str, dict], tuple[int, bytes]]


class PlutoError(Exception):
    pass


def urllib_transport(url: str, headers: dict, timeout: float = 15.0) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() or b""
    except (urllib.error.URLError, OSError) as e:
        raise PlutoError(f"can't reach Pluto TV: {getattr(e, 'reason', e)}") from e


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def parse_time(s: str) -> float | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def _img(obj) -> str:
    url = (obj or {}).get("path", "") if isinstance(obj, dict) else ""
    return "" if not url or "assets/images/default" in url else url


class PlutoClient:
    def __init__(self, client_id: str | None = None, transport: Transport = urllib_transport,
                 clock: Callable[[], float] = time.time):
        self.client_id = client_id or str(uuid.uuid4())
        self.transport, self.clock = transport, clock
        self._boot: dict | None = None
        self._boot_at = 0.0

    # ---- http ----
    def _get(self, url: str, params: dict | None = None, auth: bool = False) -> dict:
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = dict(HEADERS)
        if auth:
            headers["authorization"] = "Bearer " + self.session()["sessionToken"]
        status, body = self.transport(url, headers)
        if status == 401 and auth:          # token went stale early: boot once more
            self._boot = None
            headers["authorization"] = "Bearer " + self.session()["sessionToken"]
            status, body = self.transport(url, headers)
        if not 200 <= status < 300:
            raise PlutoError(f"Pluto TV answered HTTP {status}")
        try:
            return json.loads(body or b"{}")
        except ValueError as e:
            raise PlutoError("Pluto TV sent something unreadable") from e

    # ---- session ----
    def session(self) -> dict:
        if self._boot and self.clock() - self._boot_at < SESSION_TTL_S:
            return self._boot
        params = dict(BOOT_PARAMS, clientID=self.client_id, clientTime=iso(self.clock()))
        data = self._get(BOOT_URL, params)
        if not data.get("sessionToken"):
            raise PlutoError("Pluto TV didn't start a session")
        self._boot, self._boot_at = data, self.clock()
        return data

    # ---- data ----
    def channels(self) -> list[dict]:
        """[{id, number, name, slug, summary, logo, category}] sorted by channel number."""
        data = self._get(API + "/channels", {"channelIds": "", "offset": "0", "limit": "1000",
                                             "sort": "number:asc"}, auth=True)
        cats: dict[str, str] = {}
        try:
            for c in self._get(API + "/categories", {"offset": "0", "limit": "1000"}, auth=True).get("data", []):
                for cid in c.get("channelIDs", []) or []:
                    cats.setdefault(cid, c.get("name") or "")
        except PlutoError:
            pass                            # categories are a nicety; the guide still works without
        out = []
        for ch in data.get("data", []) or []:
            cid, name = ch.get("id"), ch.get("name")
            if not cid or not name:
                continue
            imgs = ch.get("images") or []
            logo = next((i.get("url") for i in imgs if i.get("type") == "colorLogoPNG" and i.get("url")), "") \
                or next((i.get("url") for i in imgs if i.get("type") == "solidLogoPNG" and i.get("url")), "")
            out.append({"id": cid, "number": int(ch.get("number") or 0), "name": name,
                        "slug": ch.get("slug") or "", "summary": (ch.get("summary") or "").strip(),
                        "logo": logo, "category": cats.get(cid) or "Other"})
        out.sort(key=lambda c: (c["number"] or 1_000_000, c["name"].lower()))
        return out

    def timelines(self, channel_ids: list[str], start: float, hours: int = 6) -> dict[str, list[dict]]:
        """{channel_id: [{start, stop, title, episode, description, rating, genre, image, kind}]}"""
        out: dict[str, list[dict]] = {}
        for i in range(0, len(channel_ids), TIMELINE_BATCH):
            batch = channel_ids[i:i + TIMELINE_BATCH]
            data = self._get(API + "/timelines", {"start": iso(start), "channelIds": ",".join(batch),
                                                  "duration": str(hours * 60)}, auth=True)
            for entry in data.get("data", []) or []:
                progs = out.setdefault(entry.get("channelId", ""), [])
                for tl in entry.get("timelines", []) or []:
                    p = program(tl)
                    if p:
                        progs.append(p)
        for progs in out.values():
            progs.sort(key=lambda p: p["start"])
        return out

    def stream_url(self, channel_id: str) -> str:
        s = self.session()
        host = ((s.get("servers") or {}).get("stitcher") or DEFAULT_STITCHER).rstrip("/")
        params = (s.get("stitcherParams") or "").lstrip("?&")
        q = "&".join(x for x in (params, "jwt=" + urllib.parse.quote(s["sessionToken"], safe=""),
                                 "masterJWTPassthrough=true", "includeExtendedEvents=true") if x)
        return f"{host}/v2/stitch/hls/channel/{urllib.parse.quote(channel_id, safe='')}/master.m3u8?{q}"


def program(tl: dict) -> dict | None:
    start, stop = parse_time(tl.get("start", "")), parse_time(tl.get("stop", ""))
    title = (tl.get("title") or "").strip()
    if start is None or stop is None or stop <= start or not title:
        return None
    ep = tl.get("episode") or {}
    series = ep.get("series") or {}
    kind = {"film": "movie", "tv": "series"}.get(series.get("type", ""), "")
    name = (ep.get("name") or "").strip()
    rating = (ep.get("rating") or "").strip()
    image = (_img(ep.get("poster16_9")) or _img(series.get("featuredImage")) or _img(series.get("tile"))
             or _img(ep.get("thumbnail")))
    return {"start": start, "stop": stop, "title": title,
            "episode": "" if name.lower() == title.lower() else name,
            "season": ep.get("season") or 0, "number": ep.get("number") or 0,
            "description": (ep.get("description") or "").strip(),
            "rating": "" if rating.lower() in ("not rated", "no rating") else rating,
            "genre": (ep.get("genre") or "").strip(), "image": image, "kind": kind}
