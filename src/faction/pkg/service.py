"""org.faction.Packages D-Bus service, SYSTEM bus, runs as user `faction` (docs/USERS.md §4).

Installs are device-wide. Launching happens in the profile's session (`faction-pkg run <id>`
or faction.pkg.launch), so Launch() here only returns False.

Install(arg): arg is a source string or JSON {"src", "choice"?, "accept_risk"?}.
JobFinished(ok=false) message is JSON when the caller must act:
  {"needs_choice": [...], "src"}                     bundle holds several add-ons → pick one
  {"needs_confirmation": {risk, warnings, official}, "src", "name"}  show warnings → retry with accept_risk
Local files must be readable by user `faction`: profiles copy them into /var/lib/faction/incoming first
(faction.pkg.client does this).
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor

from dbus_fast.service import ServiceInterface, method, signal

from faction.common import bus as lbus, settings
from . import catalog, installer, pending, registry, sources, store, updates

log = logging.getLogger("faction-pkg")
CHECK_EVERY_S = 30 * 60  # wake every 30 min; real checks honour updates.interval_hours


def parse_install_arg(arg: str) -> tuple[str, int | None, bool]:
    if arg.lstrip().startswith("{"):
        try:
            d = json.loads(arg)
            return str(d["src"]), d.get("choice"), bool(d.get("accept_risk", False))
        except (ValueError, KeyError, TypeError):
            pass
    return arg, None, False


def run_job(fn, args: tuple) -> tuple[bool, str]:
    """Run an install-type job and turn its outcome into (ok, message) per the contract above."""
    try:
        return True, json.dumps(fn(*args), default=str)
    except installer.NeedsChoice as nc:
        return False, json.dumps({"needs_choice": nc.candidates, "src": args[1] if len(args) > 1 else ""})
    except installer.NeedsConfirmation as nc:
        return False, json.dumps({"needs_confirmation": nc.assessment, "name": nc.name,
                                  "src": args[1] if len(args) > 1 else ""})
    except (installer.InstallError, sources.SourceError, OSError) as e:
        return False, str(e)
    except Exception as e:  # noqa: BLE001 - never kill the service
        log.exception("job failed")
        return False, f"internal error: {e}"


def _install_name(arg: str, src: str) -> str:
    """Display name for an Install job: the caller's {"name"} (the shell knows it from the
    install prompt), else the file or URL's last part."""
    if arg.lstrip().startswith("{"):
        try:
            name = json.loads(arg).get("name")
            if isinstance(name, str) and name.strip():
                return name.strip()[:80]
        except (ValueError, AttributeError):
            pass
    tail = src.rstrip("/").rsplit("/", 1)[-1]
    return (tail.split("?", 1)[0] or src)[:80]


class Packages(ServiceInterface):
    def __init__(self, loop: asyncio.AbstractEventLoop):
        super().__init__("org.faction.Packages")
        self.loop = loop
        self._store_remotes: dict[str, str] = {}
        self.pool = ThreadPoolExecutor(max_workers=1)  # one install at a time
        self._active: dict[str, dict] = {}  # job id -> Jobs() entry

    def _job(self, fn, *args, info: dict | None = None) -> str:
        """Run fn on the single worker. info ({kind, id, name}) makes the job visible to Jobs()
        so the shell can show it (Apps "installing" cards) and find it again after a restart."""
        job = uuid.uuid4().hex[:12]
        if info is not None:
            waiting = bool(self._active)
            self._active[job] = {"job": job, "kind": "install", "id": "", "name": "", "icon": "", **info,
                                 "percent": 0, "message": "Waiting for another install…" if waiting else "Starting…"}

        def progress(p: int, msg: str):
            self.loop.call_soon_threadsafe(self._progress, job, int(p), msg)

        def run():
            ok, msg = run_job(fn, (progress, *args))
            self.loop.call_soon_threadsafe(self._finish, job, ok, msg)

        self.pool.submit(run)
        if info is not None:
            first = self._active[job]
            self.loop.call_soon(self.JobProgress, job, 0, first["message"])
        return job

    def _progress(self, job: str, percent: int, message: str):
        if job in self._active:
            self._active[job].update(percent=percent, message=message)
        self.JobProgress(job, percent, message)

    def _finish(self, job: str, ok: bool, msg: str):
        info = self._active.pop(job, None)
        if not ok:
            log.warning("job %s (%s) failed: %s", job, (info or {}).get("id") or "?", msg)
        self.JobFinished(job, ok, msg)
        if ok:
            self.AppsChanged()

    @method()
    def Jobs(self) -> "s":  # noqa: N802
        """JSON [{job, kind, id, name, icon, percent, message}] for installs queued or running now."""
        return self.jobs()

    def jobs(self) -> str:
        return json.dumps(list(self._active.values()))

    # -- methods (docs/IPC.md) --
    @method()
    def Inspect(self, source: "s") -> "s":  # noqa: N802
        try:
            return json.dumps(installer.inspect(source), default=str)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"source": source, "installable": False, "reason": str(e)})

    @method()
    def Install(self, arg: "s") -> "s":  # noqa: N802
        src, choice, accept = parse_install_arg(arg)
        name = _install_name(arg, src)
        return self._job(lambda prog, s, c, a: installer.install(s, c, prog, accept_risk=a).to_json(),
                         src, choice, accept, info={"id": "install:" + src, "name": name})

    @method()
    def Remove(self, app_id: "s"):  # noqa: N802
        # keep_data: per-profile data lives in each home; profiles clean up on their side
        self._job(lambda prog, i: {"removed": installer.remove(i, keep_data=True)}, app_id)

    @method()
    def List(self) -> "s":  # noqa: N802
        return json.dumps(registry.listing(), default=str)

    @method()
    def CheckUpdates(self) -> "s":  # noqa: N802
        try:
            return json.dumps(updates.check())
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": str(e)})

    @method()
    def UpdateAll(self) -> "s":  # noqa: N802
        def run(prog):
            out = updates.update_all(prog)
            pending.check_all()  # what's still waiting: failed, or skipped because it was open
            return out
        return self._job(self._then_pending(run))

    # -- per-app updates: Store "Updates" tab, tile glyph, hold-OK menu --
    def _then_pending(self, fn):
        """Wrap a job so UpdatesChanged goes out once it has changed pending.json."""
        def run(prog, *args):
            try:
                return fn(prog, *args)
            finally:
                self.loop.call_soon_threadsafe(self._pending_changed)
        return run

    def _pending_changed(self):
        self.UpdatesChanged(json.dumps(pending.load()))

    @method()
    def PendingUpdates(self) -> "s":  # noqa: N802
        """JSON {checked, apps: [{id, name, kind: flatpak|addon, current, latest, icon}]}; no network."""
        return json.dumps(pending.load())

    @method()
    def CheckAllUpdates(self) -> "s":  # noqa: N802
        """Ask every Flatpak remote and add-on source now. Job id; UpdatesChanged when done."""
        return self._job(self._then_pending(lambda prog: pending.check_all()),
                         info={"kind": "check", "id": "updates:all", "name": "Updates"})

    @method()
    def CheckAppUpdate(self, app_id: "s") -> "s":  # noqa: N802
        """Check one app. Job id; JobFinished carries {id, update, latest?, error?}."""
        def run(prog, i):
            r = pending.check_one(i)
            r.pop("pending", None)
            return r
        return self._job(self._then_pending(run), app_id,
                         info={"kind": "check", "id": "check:" + app_id, "name": app_id})

    @method()
    def UpdateApp(self, app_id: "s", name: "s") -> "s":  # noqa: N802
        """Update one app now. Job id; JobFinished(ok) carries {id, ok, error?}."""
        def run(prog, i):
            r = pending.update_one(i, prog)
            r.pop("pending", None)
            if not r["ok"]:
                raise installer.InstallError(r.get("error") or "The update failed")
            return r
        return self._job(self._then_pending(run), app_id,
                         info={"kind": "update", "id": "update:" + app_id, "name": name or app_id})

    @method()
    def Launch(self, app_id: "s") -> "b":  # noqa: N802
        log.info("Launch(%s) ignored: apps launch in the profile session (faction-pkg run)", app_id)
        return False

    @method()
    def Catalog(self) -> "s":  # noqa: N802
        """Software center: official + community add-ons with installed/update state."""
        try:
            return json.dumps(catalog.entries(), default=str)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": str(e)})

    @method()
    def RefreshCatalog(self) -> "s":  # noqa: N802
        return self._job(lambda prog: {"indexes": len(catalog.refresh()["indexes"])})

    @method()
    async def StoreBrowse(self, query: "s") -> "s":  # noqa: N802
        """Software center: Flathub apps. Empty query = curated list, else search. [{id,name,summary,icon,installed,...}]"""
        try:
            apps = await asyncio.to_thread(store.search, query)
            # Keep the origin selected by the catalog, including non-Flathub apps.
            self._store_remotes = {a["id"]: a["remote"] for a in apps if a.get("remote")}
            return json.dumps(apps)
        except Exception as e:  # noqa: BLE001
            log.exception("store browse failed")
            return json.dumps({"error": str(e)})

    @method()
    def InstallWebsite(self, url: "s", title: "s") -> "s":
        return self._job(lambda _progress: installer.install_website(url, title),
                         info={"id": "install:" + url, "name": title or url})

    @method()
    def StoreInstall(self, app_id: "s", name: "s") -> "s":  # noqa: N802
        """Install a Flatpak app for every profile; returns a job id (JobProgress/JobFinished)."""
        remote = self._store_remotes.get(app_id, "")
        return self._job(lambda prog, i, n: store.install(i, prog, n, remote), app_id, name,
                         info={"id": app_id, "name": name or app_id, "store": True,
                               "icon": store.icon_for(app_id, remote or store.REMOTE)})

    @method()
    def StoreAddons(self) -> "s":  # noqa: N802
        """Faction add-ons in store shape; install/update with Install("store:<id>")."""
        try:
            return json.dumps(store.addons())
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": str(e)})

    @method()
    def StoreSources(self) -> "s":  # noqa: N802
        try:
            return json.dumps(store.sources())
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": str(e)})

    @method()
    def StoreAddSource(self, url: "s") -> "s":  # noqa: N802
        """Add a Flatpak repository (.flatpakrepo) or add-on index (.json). Returns a job id."""
        return self._job(lambda prog, u: store.add_source(u), url)

    @method()
    def StoreRemoveSource(self, kind: "s", key: "s") -> "s":  # noqa: N802
        return self._job(lambda prog, k, n: {"removed": store.remove_source(k, n)}, kind, key)

    # -- signals --
    @signal()
    def JobProgress(self, job: str, percent: int, message: str) -> "sis":  # noqa: N802
        return [job, percent, message]

    @signal()
    def JobFinished(self, job: str, ok: bool, message: str) -> "sbs":  # noqa: N802
        return [job, ok, message]

    @signal()
    def AppsChanged(self) -> None:  # noqa: N802
        return None

    @signal()
    def UpdatesChanged(self, state: str) -> "s":  # noqa: N802
        """pending.json changed (a check or an update finished): same JSON as PendingUpdates()."""
        return state

    @signal()
    def AddonsUpdated(self, results: str) -> "s":  # noqa: N802
        """JSON [{id, ok, version?|needs_review?|error?}] after an automatic update run."""
        return results

    # -- periodic checks --
    async def periodic(self):
        await asyncio.sleep(300)  # stay off the boot critical path
        while True:
            try:
                if settings.load().get("updates.auto", True) and updates.is_due():
                    avail = await self.loop.run_in_executor(self.pool, updates.check)
                    if avail:
                        res = await self.loop.run_in_executor(self.pool, updates.apply, avail)
                        if res:
                            self.AddonsUpdated(json.dumps(res))
                        if any(r.get("ok") for r in res):
                            self.AppsChanged()
                    await self.loop.run_in_executor(self.pool, catalog.refresh)
                    await self.loop.run_in_executor(self.pool, pending.check_all)
                    self._pending_changed()
            except Exception:  # noqa: BLE001
                log.exception("update check failed")
            await asyncio.sleep(CHECK_EVERY_S)


async def amain():
    loop = asyncio.get_running_loop()
    iface = Packages(loop)
    bus = await lbus.serve("Packages", iface)
    log.info("org.faction.Packages ready")
    loop.create_task(iface.periodic())
    await bus.wait_for_disconnect()


def main():
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    asyncio.run(amain())
