"""faction.json manifest: parsing, validation and version comparison.

Validation is done in plain Python (no jsonschema dependency) and mirrors
sdk/schema/faction.schema.json. Keep both in sync.
"""
from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass, field
from typing import Any

MANIFEST_NAME = "faction.json"
TYPES = ("web", "native", "flatpak", "android")
INPUT_MODES = ("dpad", "pointer", "gamepad", "keyboard", "passthrough")
PERMISSIONS = ("network", "media", "usb", "input", "notifications", "filesystem")
CATEGORIES = ("video", "music", "photos", "games", "tools", "news", "kids", "sports", "other")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*){1,}$")
TAG_PREFIX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FACTION_VERSION = "1.0"

# Customizations: add-ons that change how the OS behaves or looks (docs/ADDONS.md).
CUSTOM_TYPES = ("theme", "provider", "hook", "shell-plugin", "service")
SHELL_SLOTS = ("home.row", "home.hero", "settings.page", "quickmenu.tile", "overlay", "player.overlay")
HOOK_EVENTS = ("boot", "profile.signed_in", "app.launched", "app.exited", "media.started",
               "media.progress", "media.finished", "usb.added", "download.finished")


class ManifestError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


@dataclass
class Manifest:
    id: str
    name: str
    version: str
    type: str | None
    entry: str | None
    icon: str | None = None
    banner: str | None = None
    description: str = ""
    category: str = "other"
    input: list[str] = field(default_factory=lambda: ["dpad"])
    permissions: list[str] = field(default_factory=list)
    update: dict[str, Any] | None = None
    min_faction: str = "1.0"
    author: str = ""
    homepage: str = ""
    customizations: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def input_profile(self) -> str:
        return self.input[0] if self.input else "dpad"

    @property
    def has_app(self) -> bool:
        return bool(self.type)

    @property
    def kind(self) -> str:
        """'app' | 'customization' | 'app+customization'."""
        if self.has_app and self.customizations:
            return "app+customization"
        return "app" if self.has_app else "customization"

    def to_json(self) -> dict[str, Any]:
        out = dict(self.raw)
        out.update(id=self.id, name=self.name, version=self.version, input=self.input,
                   addon_kind=self.kind)
        if self.has_app:
            out.update(type=self.type, entry=self.entry)
        return out


def _is_str(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def validate(data: Any) -> list[str]:
    """Return a list of human-readable errors (empty = valid)."""
    errs: list[str] = []
    if not isinstance(data, dict):
        return ["manifest must be a JSON object"]
    for key in ("id", "name", "version"):
        if not _is_str(data.get(key)):
            errs.append(f"'{key}' is required and must be a non-empty string")
    has_custom = "customizations" in data
    if "type" in data or "entry" in data or not has_custom:
        for key in ("type", "entry"):
            if not _is_str(data.get(key)):
                errs.append(f"'{key}' is required for apps (or declare 'customizations' only)")
    if has_custom:
        errs.extend(_validate_customizations(data["customizations"]))
    if "warnings" in data and not (isinstance(data["warnings"], list)
                                   and all(_is_str(w) for w in data["warnings"])):
        errs.append("'warnings' must be a list of strings")
    if _is_str(data.get("id")) and not ID_RE.match(data["id"]):
        errs.append("'id' must be reverse-DNS, lowercase [a-z0-9._-], e.g. io.github.alice.app")
    if _is_str(data.get("version")) and parse_version(data["version"]) is None:
        errs.append("'version' must look like 1.2.3 (optionally -beta.1)")
    if _is_str(data.get("type")) and data["type"] not in TYPES:
        errs.append(f"'type' must be one of {', '.join(TYPES)}")
    if data.get("type") in ("native", "android") and _is_str(data.get("entry")):
        if data["entry"].startswith("/") or ".." in data["entry"].split("/"):
            errs.append("'entry' must be a relative path inside the package")
    if data.get("type") == "android" and _is_str(data.get("entry")) and not data["entry"].endswith(".apk"):
        errs.append("android apps need 'entry' pointing to an .apk inside the package")
    if "input" in data:
        inp = data["input"]
        if not isinstance(inp, list) or not inp or any(m not in INPUT_MODES for m in inp):
            errs.append(f"'input' must be a non-empty list of {', '.join(INPUT_MODES)}")
    if "permissions" in data:
        p = data["permissions"]
        if not isinstance(p, list) or any(x not in PERMISSIONS for x in p):
            errs.append(f"'permissions' must be a list of {', '.join(PERMISSIONS)}")
    if "category" in data and data["category"] not in CATEGORIES:
        errs.append(f"'category' must be one of {', '.join(CATEGORIES)}")
    for k in ("icon", "banner", "description", "author", "homepage", "min_faction", "user_agent",
              "remote", "flatpakref"):
        if k in data and not isinstance(data[k], str):
            errs.append(f"'{k}' must be a string")
    for k in ("icon", "banner"):
        v = data.get(k)
        if isinstance(v, str) and (v.startswith("/") or ".." in v.split("/")):
            errs.append(f"'{k}' must be a relative path inside the package")
    if "update" in data:
        errs.extend(_validate_update(data["update"]))
    if isinstance(data.get("min_faction"), str) and parse_version(data["min_faction"]) is None:
        errs.append("'min_faction' must be a version like 1.0")
    return errs


def _rel_ok(v) -> bool:
    return _is_str(v) and not v.startswith("/") and ".." not in v.split("/")


def _validate_customizations(cs: Any) -> list[str]:
    if not isinstance(cs, list) or not cs:
        return ["'customizations' must be a non-empty list"]
    errs = []
    for i, c in enumerate(cs):
        where = f"customizations[{i}]"
        if not isinstance(c, dict):
            errs.append(f"{where} must be an object")
            continue
        t = c.get("type")
        if t not in CUSTOM_TYPES:
            errs.append(f"{where}.type must be one of {', '.join(CUSTOM_TYPES)}")
            continue
        if not _rel_ok(c.get("path")):
            errs.append(f"{where}.path must be a relative path inside the package")
        if t == "shell-plugin" and c.get("slot") not in SHELL_SLOTS:
            errs.append(f"{where}.slot must be one of {', '.join(SHELL_SLOTS)}")
        if t == "hook":
            ev = c.get("events")
            if not isinstance(ev, list) or not ev or any(e not in HOOK_EVENTS for e in ev):
                errs.append(f"{where}.events must list events from {', '.join(HOOK_EVENTS)}")
        if "name" in c and not _is_str(c["name"]):
            errs.append(f"{where}.name must be a string")
    return errs


def _validate_update(u: Any) -> list[str]:
    if not isinstance(u, dict):
        return ["'update' must be an object"]
    t = u.get("type")
    if t == "github":
        errs = []
        if not (isinstance(u.get("repo"), str) and REPO_RE.match(u["repo"])):
            errs.append("'update.repo' must be 'owner/name'")
        if "asset" in u and not _is_str(u["asset"]):
            errs.append("'update.asset' must be a glob string like '*.faction'")
        if "tag_prefix" in u and not (_is_str(u["tag_prefix"]) and TAG_PREFIX_RE.match(u["tag_prefix"])):
            errs.append("'update.tag_prefix' must look like 'myaddon-v'")
        return errs
    if t == "url":
        url = u.get("url")
        if not (isinstance(url, str) and url.startswith("https://")):
            return ["'update.url' must be an https:// URL to latest.json"]
        return []
    if t == "none":
        return []
    return ["'update.type' must be 'github', 'url' or 'none'"]


def parse(data: dict[str, Any]) -> Manifest:
    errs = validate(data)
    if errs:
        raise ManifestError(errs)
    return Manifest(
        id=data["id"], name=data["name"], version=data["version"], type=data.get("type"),
        entry=data.get("entry"), customizations=[dict(c) for c in data.get("customizations", [])],
        warnings=list(data.get("warnings", [])), icon=data.get("icon"), banner=data.get("banner"),
        description=data.get("description", ""), category=data.get("category", "other"),
        input=list(data.get("input", ["dpad"])), permissions=list(data.get("permissions", [])),
        update=data.get("update"), min_faction=data.get("min_faction", "1.0"),
        author=data.get("author", ""), homepage=data.get("homepage", ""), raw=dict(data),
    )


def loads(text: str | bytes) -> Manifest:
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ManifestError([f"faction.json is not valid JSON: {e}"]) from e
    return parse(data)


# ---- versions -------------------------------------------------------------

_VER_RE = re.compile(r"^v?(\d+(?:\.\d+)*)(?:[-.+]?([A-Za-z]+)[.-]?(\d*))?(?:\+.*)?$")
_PRE_RANK = {"dev": 0, "a": 1, "alpha": 1, "b": 2, "beta": 2, "rc": 3, "pre": 3}


def parse_version(v: str):
    """Return a sortable key, or None. '1.2' == '1.2.0'; pre-releases sort before final."""
    m = _VER_RE.match(v.strip()) if isinstance(v, str) else None
    if not m:
        return None
    nums = [int(x) for x in m.group(1).split(".")]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    tag = (m.group(2) or "").lower()
    if tag and tag not in _PRE_RANK:
        return None
    pre = (_PRE_RANK[tag], int(m.group(3) or 0)) if tag else (99, 0)
    return (tuple(nums), pre)


def is_newer(candidate: str, current: str) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    if a is None or b is None:
        return False
    return a > b


def compatible(m: Manifest, faction_version: str = FACTION_VERSION) -> bool:
    req, have = parse_version(m.min_faction), parse_version(faction_version)
    return req is None or have is None or have >= req


def asset_matches(name: str, pattern: str | None) -> bool:
    return fnmatch.fnmatch(name.lower(), (pattern or "*.faction").lower())
