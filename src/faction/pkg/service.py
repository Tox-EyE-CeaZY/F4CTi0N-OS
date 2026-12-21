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
from . import catalog, installer, registry, sources, store, updates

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


class Packages(ServiceInterface):
    def __init__(self, loop: asyncio.AbstractEventLoop):
        super().__init__("org.faction.Packages")
        self.loop = loop
        self._store_remotes: dict[str, str] = {}
        self.pool = ThreadPoolExecutor(max_workers=1)  # one install at a time

    def _job(self, fn, *args) -> str:
        job = uuid.uuid4().hex[:12]

        def progress(p: int, msg: str):
            self.loop.call_soon_threadsafe(self.JobProgress, job, int(p), msg)

        def run():
            ok, msg = run_job(fn, (progress, *args))
            self.loop.call_soon_threadsafe(self._finish, job, ok, msg)

        self.pool.submit(run)
        return job

    def _finish(self, job: str, ok: bool, msg: str):
        self.JobFinished(job, ok, msg)
        if ok:
            self.AppsChanged()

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
        return self._job(lambda prog, s, c, a: installer.install(s, c, prog, accept_risk=a).to_json(),
                         src, choice, accept)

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
        return self._job(lambda prog: updates.apply(updates.check(), prog))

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
        return self._job(lambda _progress: installer.install_website(url, title))

    @method()
    def StoreInstall(self, app_id: "s", name: "s") -> "s":  # noqa: N802
        """Install a Flatpak app for every profile; returns a job id (JobProgress/JobFinished)."""
        remote = self._store_remotes.get(app_id, "")
        return self._job(lambda prog, i, n: store.install(i, prog, n, remote), app_id, name)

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
