"""Install / remove add-ons of every supported kind.

Add-ons are Apps, Customizations, or both (docs/ADDONS.md). Every install is
risk-assessed (risk.py). Anything not "low" risk, and anything not from the
official index, needs accept_risk=True: the caller must have shown the warnings.

Entry points are synchronous and report progress through callback(percent, message).
"""
from __future__ import annotations

import configparser
import os
import shutil
import stat
import hashlib
import tempfile
from urllib.parse import urlsplit, urlunsplit
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from faction.common import paths
from . import catalog, detect, manifest as mf, registry, risk, sources, storage, system

Progress = Callable[[int, str], None]


class InstallError(RuntimeError):
    pass


class NeedsChoice(InstallError):
    """A bundle contains several add-ons; caller must pick one via choice=<index>."""

    def __init__(self, candidates: list[dict]):
        self.candidates = candidates
        super().__init__(f"bundle contains {len(candidates)} add-ons; choose one")


class NeedsConfirmation(InstallError):
    """Risky add-on: caller must show `assessment["warnings"]` and retry with accept_risk=True."""

    def __init__(self, name: str, assessment: dict):
        self.name = name
        self.assessment = assessment
        super().__init__(f"{name} needs confirmation ({assessment['risk']} risk)")


@dataclass
class Result:
    id: str
    name: str
    version: str
    type: str | None
    updated: bool = False
    addon_kind: str = "app"
    risk: str = "low"
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Opts:
    choice: int | None = None
    accept_risk: bool = False
    max_risk: str | None = None      # updates: refuse if risk grew past this (needs review)
    origin: dict | None = None       # update source learned from where it came from
    source: str | None = None
    version_hint: str | None = None
    repo: str | None = None          # GitHub repo it was fetched from (for "official")


def _noop(_p: int, _m: str) -> None:
    pass


# ---- public API -----------------------------------------------------------

def inspect(source: str, get_json=None, downloader=None) -> dict:
    """Describe what installing `source` would do: manifest, kind, risk, warnings.

    Remote sources are downloaded into the cache so the prompt can show real warnings;
    the install that follows reuses the download.
    """
    try:
        prefix = catalog.tag_prefix(source)
        source = catalog.resolve(source)
        path, origin, _tmp = sources.fetch(source, None, get_json, downloader, cache=True, tag_prefix=prefix)
    except sources.SourceError as e:
        return {"source": source, "installable": False, "reason": str(e)}
    res = detect.inspect_file(path)
    res["source"] = source
    repo = origin.get("repo") if origin else None
    if origin:
        res["remote"] = True
        res["version"] = origin.get("version")
        res["repo"] = repo
    m = res.get("manifest")
    if res.get("installable") and m:
        man = mf.parse({k: v for k, v in m.items() if k != "addon_kind"})
        if (cur := registry.get(man.id)):
            res["installed_version"] = cur.get("version")
            res["is_update"] = mf.is_newer(man.version, cur.get("version", "0"))
        if man.has_app:
            ok, why = _type_supported(man.type)
            if not ok:
                res.update(installable=False, reason=why)
        res.update(risk.assess(man, catalog.is_official(man.id, repo)))
        res["addon_kind"] = man.kind
    elif res.get("installable"):
        # flatpak / apk single files: no manifest
        res.update(risk="low", official=False, needs_confirmation=True,
                   warnings=["Not from the official add-on list. Only install it if you trust where it came from."])
    return res


def install(source: str, choice: int | None = None, progress: Progress | None = None,
            get_json=None, downloader=None, accept_risk: bool = False) -> Result:
    progress = progress or _noop
    progress(0, "Preparing")
    try:
        prefix = catalog.tag_prefix(source)
        source = catalog.resolve(source)
        path, origin, is_temp = sources.fetch(source, progress, get_json, downloader, cache=True,
                                              tag_prefix=prefix)
    except sources.SourceError as e:
        raise InstallError(str(e)) from e
    origin = dict(origin) if origin else None
    version_hint = origin.pop("version", None) if origin else None
    opts = Opts(choice=choice, accept_risk=accept_risk, origin=origin, source=source,
                version_hint=version_hint, repo=origin.get("repo") if origin else None)
    try:
        return install_file(path, progress, opts)
    finally:
        if is_temp:
            sources.cleanup(path)


def install_file(path: Path, progress: Progress | None = None, opts: Opts | None = None) -> Result:
    progress = progress or _noop
    opts = opts or Opts()
    kind = detect.kind_of(path)
    if kind is None:
        raise InstallError(f"{path.name} is not an installable file")
    src_info = {"source": opts.source or str(path)}
    if kind in ("flatpak", "flatpakref", "apk") and not opts.accept_risk:
        raise NeedsConfirmation(path.name, {"risk": "low", "official": False, "needs_confirmation": True,
                                            "warnings": ["Not from the official add-on list."]})
    if kind in ("flatpak", "flatpakref"):
        return _install_flatpak_file(path, kind, progress, src_info)
    if kind == "apk":
        return _install_apk(path, opts.version_hint, progress, src_info, opts.origin)
    if kind == "faction":
        with zipfile.ZipFile(path) as zf:
            return _install_faction_zip(zf, "", progress, opts, src_info)
    # zip bundle
    try:
        cands = [c for c in detect.scan_zip(path) if not c.errors]
    except (zipfile.BadZipFile, ValueError) as e:
        raise InstallError(f"cannot read {path.name}: {e}") from e
    if not cands:
        raise InstallError(f"no add-on found inside {path.name}")
    if opts.choice is None and len(cands) > 1:
        raise NeedsChoice([c.to_json() for c in cands])
    if opts.choice is not None and not 0 <= opts.choice < len(cands):
        raise InstallError("invalid choice")
    c = cands[opts.choice or 0]
    with zipfile.ZipFile(path) as zf:
        if c.kind == "faction-dir":
            return _install_faction_zip(zf, c.member, progress, opts, src_info)
        with tempfile.TemporaryDirectory(dir=storage.cache_dir()) as td:
            inner = Path(td) / Path(c.member).name
            with zf.open(c.member) as s, open(inner, "wb") as d:
                shutil.copyfileobj(s, d)
            sub = Opts(**{**opts.__dict__, "choice": None})
            return install_file(inner, progress, sub)


def install_website(url: str, title: str) -> dict:
    """Register an explicitly selected site as a Faction app window."""
    try:
        parts = urlsplit(url)
        if (len(url) > 4096 or parts.scheme not in ("http", "https") or not parts.hostname
                or parts.username or parts.password or any(ord(c) < 33 for c in url)
                or "\\" in url or (parts.port is not None and parts.port == 0)):
            raise ValueError
    except ValueError as exc:
        raise InstallError("Choose an HTTP or HTTPS web page") from exc
    # Drop fragments from the identity but preserve the full selected launch URL.
    identity = urlunsplit(parts._replace(fragment=""))
    app_id = "web.site." + hashlib.sha256(identity.encode()).hexdigest()[:24]
    name = " ".join(title.split())[:100] or parts.hostname
    entry = {"id": app_id, "name": name, "type": "web", "kind": "website", "addon_kind": "app",
             "entry": url, "version": "web", "input": ["dpad"], "category": "other"}
    previous = registry.get(app_id)
    if previous and previous.get("installed_at"):
        entry["installed_at"] = previous["installed_at"]
    registry.put(entry)
    return {"id": app_id, "name": name}


def remove(app_id: str, keep_data: bool = False) -> bool:
    e = registry.get(app_id)
    if e is None:
        return False
    if e.get("flatpak_ref"):
        r = system.runner.run(["flatpak", "uninstall", system.FLATPAK_SCOPE, "-y", "--noninteractive",
                               e["flatpak_ref"]])
        if r.returncode != 0 and "not installed" not in (r.stderr or ""):
            raise InstallError(f"flatpak uninstall failed: {r.stderr.strip()[:300]}")
    if e.get("android_package"):
        r = system.runner.run(["waydroid", "app", "remove", e["android_package"]])
        if r.returncode != 0:
            raise InstallError(f"waydroid remove failed: {r.stderr.strip()[:300]}")
    d = paths.APPS_DIR / app_id
    if d.is_dir():
        shutil.rmtree(d)
    if not keep_data:  # only this profile's data; other profiles: `faction-pkg clean-data`
        shutil.rmtree(paths.APP_DATA / app_id, ignore_errors=True)
    registry.delete(app_id)
    return True


def clean_data() -> list[str]:
    """Remove this profile's data for add-ons that are no longer installed."""
    installed = registry.load()
    removed = []
    if paths.APP_DATA.is_dir():
        for d in paths.APP_DATA.iterdir():
            if d.is_dir() and d.name not in installed:
                shutil.rmtree(d, ignore_errors=True)
                removed.append(d.name)
    return removed


# ---- helpers --------------------------------------------------------------

def _type_supported(t: str | None) -> tuple[bool, str]:
    if t == "android":
        return system.android_available()
    if t == "flatpak":
        return system.flatpak_available()
    return True, ""


def _extract(zf: zipfile.ZipFile, prefix: str, dest: Path) -> None:
    detect.check_zip(zf)
    dest_res = dest.resolve()
    for info in zf.infolist():
        name = info.filename
        if not name.startswith(prefix) or name == prefix:
            continue
        rel = name[len(prefix):]
        if "__MACOSX" in rel or not rel:
            continue
        target = (dest / rel).resolve()
        if dest_res not in target.parents and target != dest_res:
            raise InstallError(f"unsafe path in package: {name}")
        if name.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
            os.chmod(target, 0o755)
            continue
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            continue  # never materialise symlinks from packages
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info) as s, open(target, "wb") as d:
            shutil.copyfileobj(s, d)
        os.chmod(target, 0o755 if mode & 0o111 else 0o644)
    for d in dest.rglob("*"):
        if d.is_dir():
            os.chmod(d, 0o755)


def _check_contents(m: mf.Manifest, names: set[str], prefix: str) -> None:
    if m.has_app:
        if m.type in ("native", "android") and prefix + m.entry not in names:
            raise InstallError(f"entry '{m.entry}' is missing from the package")
        if m.type == "web" and not m.entry.startswith(("https://", "http://")) and prefix + m.entry not in names:
            raise InstallError(f"entry '{m.entry}' is missing from the package")
    for c in m.customizations:
        p = prefix + c["path"].rstrip("/")
        if p not in names and not any(n.startswith(p + "/") for n in names):
            raise InstallError(f"customization path '{c['path']}' is missing from the package")


def _install_faction_zip(zf: zipfile.ZipFile, prefix: str, progress: Progress,
                       opts: Opts, src_info: dict) -> Result:
    try:
        m = detect.read_faction_manifest(zf, prefix)
    except mf.ManifestError as e:
        raise InstallError(f"invalid faction.json: {e}") from e
    if not mf.compatible(m):
        raise InstallError(f"{m.name} needs version {m.min_faction} or newer of the system")
    if m.has_app:
        ok, why = _type_supported(m.type)
        if not ok:
            raise InstallError(why)
    _check_contents(m, set(zf.namelist()), prefix)
    official = catalog.is_official(m.id, opts.repo)
    assessment = risk.assess(m, official)
    if opts.max_risk is not None:
        if risk.LEVELS.index(assessment["risk"]) > risk.LEVELS.index(opts.max_risk):
            raise NeedsConfirmation(m.name, assessment)
    elif assessment["needs_confirmation"] and not opts.accept_risk:
        raise NeedsConfirmation(m.name, assessment)

    progress(30, f"Installing {m.name}")
    paths.APPS_DIR.mkdir(parents=True, exist_ok=True)
    final = paths.APPS_DIR / m.id
    stage = Path(tempfile.mkdtemp(dir=paths.APPS_DIR, prefix=f".stage-{m.id}-"))
    old = registry.get(m.id)
    try:
        _extract(zf, prefix, stage)
        if m.type == "native":
            ep = stage / m.entry
            ep.chmod(ep.stat().st_mode | 0o111)
        for c in m.customizations:
            if c["type"] in ("hook", "service", "provider"):
                ep = stage / c["path"]
                if ep.is_file():
                    ep.chmod(0o755)
        update = m.update if m.update and m.update.get("type") != "none" else (None if m.update else opts.origin)
        entry: dict[str, Any] = {
            "id": m.id, "name": m.name, "version": m.version, "type": m.type, "kind": "faction",
            "addon_kind": m.kind, "entry": m.entry, "category": m.category,
            "description": m.description, "input": m.input, "permissions": m.permissions,
            "path": str(final), "user_agent": m.raw.get("user_agent"),
            "icon": str(final / m.icon) if m.icon else None,
            "banner": str(final / m.banner) if m.banner else None,
            "customizations": [dict(c, path=str(final / c["path"])) for c in m.customizations],
            "risk": assessment["risk"], "warnings": assessment["warnings"], "official": official,
            "update": update, "repo": opts.repo, **src_info,
        }
        if m.type == "flatpak":
            progress(50, f"Installing {m.name} from Flathub")
            entry["flatpak_ref"] = _flatpak_install_ref(m, stage)
        if m.type == "android":
            progress(50, f"Installing {m.name} into Android")
            entry["android_package"] = _waydroid_install(stage / m.entry)
        backup = None
        if final.exists():
            backup = final.with_name(f".old-{m.id}")
            shutil.rmtree(backup, ignore_errors=True)
            final.rename(backup)
        stage.chmod(0o755)  # shared by every profile
        stage.rename(final)
        if backup:
            shutil.rmtree(backup, ignore_errors=True)
        if old:
            entry["installed_at"] = old.get("installed_at")
        registry.put(entry)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    progress(100, f"{m.name} installed")
    return Result(m.id, m.name, m.version, m.type, updated=old is not None, addon_kind=m.kind,
                  risk=assessment["risk"], warnings=assessment["warnings"])


def _flatpak_install_ref(m: mf.Manifest, stage: Path) -> str:
    raw = m.raw
    if raw.get("flatpakref"):
        cmd = ["flatpak", "install", system.FLATPAK_SCOPE, "-y", "--noninteractive", "--from",
               str(stage / raw["flatpakref"])]
    else:
        remote = raw.get("remote", "flathub")
        _ensure_flathub(remote)
        cmd = ["flatpak", "install", system.FLATPAK_SCOPE, "-y", "--noninteractive", remote, m.entry]
    r = system.runner.run(cmd)
    if r.returncode != 0:
        raise InstallError(f"flatpak install failed: {(r.stderr or r.stdout).strip()[:300]}")
    return m.entry


def _ensure_flathub(remote: str) -> None:
    if remote == "flathub":
        system.runner.run(["flatpak", "remote-add", system.FLATPAK_SCOPE, "--if-not-exists", "flathub",
                           "https://dl.flathub.org/repo/flathub.flatpakrepo"], timeout=120)


def _install_flatpak_file(path: Path, kind: str, progress: Progress, src_info: dict) -> Result:
    ok, why = system.flatpak_available()
    if not ok:
        raise InstallError(why)
    name, app_ref = path.stem, None
    if kind == "flatpakref":
        cp = configparser.ConfigParser()
        try:
            cp.read_string(path.read_text(errors="replace"))
            app_ref = cp.get("Flatpak Ref", "Name", fallback=None)
            name = cp.get("Flatpak Ref", "Title", fallback=app_ref or name)
        except configparser.Error as e:
            raise InstallError(f"invalid .flatpakref: {e}") from e
    progress(20, f"Installing {name}")
    before = system.flatpak_apps()
    flag = "--from" if kind == "flatpakref" else "--bundle"
    r = system.runner.run(["flatpak", "install", system.FLATPAK_SCOPE, "-y", "--noninteractive", flag, str(path)])
    if r.returncode != 0:
        raise InstallError(f"flatpak install failed: {(r.stderr or r.stdout).strip()[:300]}")
    if not app_ref:
        new = sorted(system.flatpak_apps() - before)
        app_ref = new[0] if new else path.stem
    old = registry.get(app_ref)
    registry.put({
        "id": app_ref, "name": name, "version": "flatpak", "type": "flatpak", "kind": kind,
        "addon_kind": "app", "entry": app_ref, "flatpak_ref": app_ref, "input": ["dpad"],
        "category": "other", "risk": "low", "official": False,
        "update": None,  # flatpak updates are faction-updater's job
        **({"installed_at": old["installed_at"]} if old else {}), **src_info,
    })
    progress(100, f"{name} installed")
    return Result(app_ref, name, "flatpak", "flatpak", updated=old is not None)


def _waydroid_install(apk: Path) -> str:
    before = system.waydroid_packages()
    r = system.runner.run(["waydroid", "app", "install", str(apk)], timeout=600)
    if r.returncode != 0:
        raise InstallError(f"Android install failed: {(r.stderr or r.stdout).strip()[:300]}")
    new = sorted(system.waydroid_packages() - before)
    return new[0] if new else apk.stem


def _install_apk(path: Path, version: str | None, progress: Progress, src_info: dict,
                 origin: dict | None) -> Result:
    ok, why = system.android_available()
    if not ok:
        raise InstallError(why)
    progress(20, f"Installing {path.name} into Android")
    pkg = _waydroid_install(path)
    old = registry.get(pkg)
    registry.put({
        "id": pkg, "name": path.stem, "version": version or "0", "type": "android", "kind": "apk",
        "addon_kind": "app", "entry": pkg, "android_package": pkg, "input": ["dpad"],
        "category": "other", "risk": "low", "official": False, "update": origin,
        **({"installed_at": old["installed_at"]} if old else {}), **src_info,
    })
    progress(100, f"{path.stem} installed")
    return Result(pkg, path.stem, version or "0", "android", updated=old is not None)
