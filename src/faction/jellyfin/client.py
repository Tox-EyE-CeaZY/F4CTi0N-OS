"""Minimal Jellyfin REST client (stdlib only).

Targets Jellyfin 10.8+. Newer routes (10.9+: /UserItems/Resume, /UserViews, POST QuickConnect)
are tried first, with automatic fallback to the legacy /Users/{id}/... routes on 404/405.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from .. import __version__ as FACTION_VERSION

CLIENT_NAME = "F4CTi0N"
TICKS_PER_SECOND = 10_000_000

# transport(method, url, headers, body) -> (status, body_bytes)
Transport = Callable[[str, str, dict, bytes | None], tuple[int, bytes]]


class JellyfinError(Exception):
    def __init__(self, status: int, message: str = ""):
        super().__init__(f"HTTP {status}: {message}" if message else f"HTTP {status}")
        self.status = status


class AuthError(JellyfinError):
    pass


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None,
                     timeout: float = 10.0) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() or b""
    except (urllib.error.URLError, OSError) as e:
        raise JellyfinError(0, str(e)) from e


def normalize_address(addr: str) -> str:
    addr = addr.strip().rstrip("/")
    if "://" not in addr:
        addr = "http://" + addr
    p = urllib.parse.urlparse(addr)
    if p.port is None and p.scheme == "http" and not p.path:
        addr += ":8096"
    return addr


class JellyfinClient:
    ITEM_FIELDS = "Overview,PrimaryImageAspectRatio,MediaSourceInfo,Genres,ProductionYear"

    def __init__(self, address: str, device_id: str, device_name: str = "F4CTi0N OS",
                 token: str | None = None, user_id: str | None = None,
                 transport: Transport | None = None):
        self.address = normalize_address(address)
        self.device_id = device_id
        self.device_name = device_name
        self.token = token
        self.user_id = user_id
        self._t = transport or urllib_transport

    # ---------- plumbing ----------
    def auth_header(self) -> str:
        parts = [f'Client="{CLIENT_NAME}"', f'Device="{self.device_name}"',
                 f'DeviceId="{self.device_id}"', f'Version="{FACTION_VERSION}"']
        if self.token:
            parts.append(f'Token="{self.token}"')
        return "MediaBrowser " + ", ".join(parts)

    def request(self, method: str, path: str, params: dict | None = None,
                body: Any = None) -> Any:
        url = self.address + path
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        headers = {"Authorization": self.auth_header(), "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        status, raw = self._t(method, url, headers, data)
        if status in (401, 403):
            raise AuthError(status, raw[:200].decode("utf-8", "replace"))
        if status >= 400 or status == 0:
            raise JellyfinError(status, raw[:200].decode("utf-8", "replace"))
        if not raw:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return raw.decode("utf-8", "replace")

    def _first(self, attempts: list[tuple[str, str, dict | None]]) -> Any:
        """Try routes in order; fall through on 404/405 (route not on this server version)."""
        last: JellyfinError | None = None
        for method, path, params in attempts:
            try:
                return self.request(method, path, params)
            except AuthError:
                raise
            except JellyfinError as e:
                if e.status not in (404, 405):
                    raise
                last = e
        assert last is not None
        raise last

    # ---------- server / auth ----------
    def public_info(self) -> dict:
        return self.request("GET", "/System/Info/Public")

    def _accept_auth(self, res: dict) -> dict:
        self.token = res["AccessToken"]
        self.user_id = res["User"]["Id"]
        return res

    def login(self, username: str, password: str) -> dict:
        res = self.request("POST", "/Users/AuthenticateByName", body={"Username": username, "Pw": password})
        return self._accept_auth(res)

    def quick_connect_start(self) -> dict:
        """Returns {'Code': '123456', 'Secret': '...'}; the user enters Code in another Jellyfin app."""
        return self._first([("POST", "/QuickConnect/Initiate", None),
                            ("GET", "/QuickConnect/Initiate", None)])

    def quick_connect_poll(self, secret: str) -> bool:
        res = self.request("GET", "/QuickConnect/Connect", {"secret": secret})
        return bool(res and res.get("Authenticated"))

    def quick_connect_finish(self, secret: str) -> dict:
        res = self.request("POST", "/Users/AuthenticateWithQuickConnect", body={"Secret": secret})
        return self._accept_auth(res)

    def quick_connect(self, on_code: Callable[[str], None], timeout: float = 300,
                      interval: float = 2.0, sleep: Callable[[float], None] = time.sleep) -> dict:
        qc = self.quick_connect_start()
        on_code(qc["Code"])
        waited = 0.0
        while waited < timeout:
            if self.quick_connect_poll(qc["Secret"]):
                return self.quick_connect_finish(qc["Secret"])
            sleep(interval)
            waited += interval
        raise AuthError(408, "Quick Connect timed out")

    def logout(self) -> None:
        try:
            self.request("POST", "/Sessions/Logout")
        finally:
            self.token = None

    # ---------- library ----------
    def _items(self, res: Any) -> list[dict]:
        if isinstance(res, dict):
            return res.get("Items", [])
        return res or []

    def views(self) -> list[dict]:
        return self._items(self._first([
            ("GET", "/UserViews", {"userId": self.user_id}),
            ("GET", f"/Users/{self.user_id}/Views", None)]))

    def resume(self, limit: int = 12, media: str = "Video") -> list[dict]:
        p = {"limit": limit, "mediaTypes": media, "fields": self.ITEM_FIELDS, "enableImageTypes": "Primary,Backdrop,Thumb"}
        return self._items(self._first([
            ("GET", "/UserItems/Resume", dict(p, userId=self.user_id)),
            ("GET", f"/Users/{self.user_id}/Items/Resume", p)]))

    def next_up(self, limit: int = 12) -> list[dict]:
        return self._items(self.request("GET", "/Shows/NextUp", {
            "userId": self.user_id, "limit": limit, "fields": self.ITEM_FIELDS}))

    def latest(self, parent_id: str | None = None, limit: int = 16) -> list[dict]:
        p = {"limit": limit, "parentId": parent_id, "fields": self.ITEM_FIELDS}
        return self._items(self._first([
            ("GET", "/Items/Latest", dict(p, userId=self.user_id)),
            ("GET", f"/Users/{self.user_id}/Items/Latest", p)]))

    def items(self, parent_id: str | None = None, types: str | None = None, start: int = 0,
              limit: int = 50, search: str | None = None, sort: str = "SortName") -> dict:
        p = {"parentId": parent_id, "includeItemTypes": types, "startIndex": start, "limit": limit,
             "searchTerm": search, "recursive": "true" if (types or search) else None,
             "sortBy": sort, "fields": self.ITEM_FIELDS}
        return self._first([("GET", "/Items", dict(p, userId=self.user_id)),
                            ("GET", f"/Users/{self.user_id}/Items", p)])

    def item(self, item_id: str) -> dict:
        return self._first([("GET", f"/Items/{item_id}", {"userId": self.user_id}),
                            ("GET", f"/Users/{self.user_id}/Items/{item_id}", None)])

    def search(self, term: str, limit: int = 30) -> list[dict]:
        return self._items(self.items(search=term, limit=limit,
                                      types="Movie,Series,Episode,MusicAlbum,Audio"))

    # ---------- urls ----------
    def image_url(self, item: dict, kind: str = "Primary", max_width: int = 600) -> str | None:
        """kind: Primary | Backdrop | Thumb. Falls back to series/parent art for episodes."""
        tags = item.get("ImageTags") or {}
        iid = item.get("Id")
        tag = tags.get(kind)
        if kind == "Backdrop":
            bt = item.get("BackdropImageTags") or []
            if bt:
                tag = bt[0]
            elif item.get("ParentBackdropImageTags"):
                iid, tag = item.get("ParentBackdropItemId"), item["ParentBackdropImageTags"][0]
        if not tag and kind == "Thumb" and item.get("ParentThumbItemId"):
            iid, tag = item["ParentThumbItemId"], item.get("ParentThumbImageTag")
        if not tag and kind == "Primary" and item.get("SeriesPrimaryImageTag"):
            iid, tag = item.get("SeriesId"), item["SeriesPrimaryImageTag"]
        if not tag or not iid:
            return None
        q = urllib.parse.urlencode({"tag": tag, "maxWidth": max_width, "quality": 90})
        return f"{self.address}/Items/{iid}/Images/{kind}?{q}"

    def stream_url(self, item_id: str, media_source_id: str | None = None) -> str:
        """Direct (static) stream; mpv decodes everything, so no server transcode needed."""
        q = {"static": "true", "api_key": self.token, "mediaSourceId": media_source_id or item_id,
             "deviceId": self.device_id}
        return f"{self.address}/Videos/{item_id}/stream?{urllib.parse.urlencode(q)}"

    def audio_url(self, item_id: str) -> str:
        q = {"static": "true", "api_key": self.token, "deviceId": self.device_id}
        return f"{self.address}/Audio/{item_id}/stream?{urllib.parse.urlencode(q)}"

    def subtitle_urls(self, item: dict) -> list[str]:
        out = []
        for src in item.get("MediaSources") or []:
            for s in src.get("MediaStreams") or []:
                if s.get("Type") == "Subtitle" and s.get("IsExternal") and s.get("DeliveryUrl"):
                    out.append(self.address + s["DeliveryUrl"])
        return out

    # ---------- playback reporting ----------
    def _play_body(self, item_id: str, position_s: float, paused: bool = False, **extra) -> dict:
        b = {"ItemId": item_id, "PositionTicks": int(position_s * TICKS_PER_SECOND),
             "IsPaused": paused, "PlayMethod": "DirectPlay", "CanSeek": True}
        b.update(extra)
        return b

    def report_start(self, item_id: str, position_s: float = 0) -> None:
        self.request("POST", "/Sessions/Playing", body=self._play_body(item_id, position_s))

    def report_progress(self, item_id: str, position_s: float, paused: bool = False) -> None:
        self.request("POST", "/Sessions/Playing/Progress",
                     body=self._play_body(item_id, position_s, paused, EventName="timeupdate"))

    def report_stopped(self, item_id: str, position_s: float) -> None:
        self.request("POST", "/Sessions/Playing/Stopped", body=self._play_body(item_id, position_s))

    def mark_played(self, item_id: str) -> None:
        self._first([("POST", f"/UserPlayedItems/{item_id}", {"userId": self.user_id}),
                     ("POST", f"/Users/{self.user_id}/PlayedItems/{item_id}", None)])


def resume_seconds(item: dict) -> float:
    return (item.get("UserData") or {}).get("PlaybackPositionTicks", 0) / TICKS_PER_SECOND
