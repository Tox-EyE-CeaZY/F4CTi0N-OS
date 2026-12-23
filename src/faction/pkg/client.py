"""Profile-side client for the system org.faction.Packages service (used by the CLI and the
browser native host when this process can't write the shared install location)."""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from faction.common import bus as lbus
from . import sources, storage


class ServiceError(RuntimeError):
    pass


def stage_local(source: str) -> str:
    """Copy a local file into the shared incoming folder so user `faction` can read it."""
    kind, value = sources.classify(source)
    if kind != "file":
        return source
    inc = storage.incoming_dir()
    if not inc.is_dir():
        raise ServiceError(f"{inc} missing (image must create it 2770 faction:faction)")
    d = Path(tempfile.mkdtemp(dir=inc))
    d.chmod(0o2770)
    dst = d / Path(value).name
    shutil.copyfile(value, dst)
    dst.chmod(0o640)
    return str(dst)


async def _job(method: str, arg, progress: Callable[[int, str], None] | None) -> tuple[bool, str]:
    iface = await lbus.proxy("Packages")
    done: asyncio.Future = asyncio.get_running_loop().create_future()
    job_id = {"id": None}
    early: list = []

    def on_progress(job, p, msg):
        if progress and job == job_id["id"]:
            progress(p, msg)

    def on_finished(job, ok, msg):
        if job_id["id"] is None:
            early.append((job, ok, msg))
        elif job == job_id["id"] and not done.done():
            done.set_result((ok, msg))

    iface.on_job_progress(on_progress)
    iface.on_job_finished(on_finished)
    call = getattr(iface, f"call_{method}")
    args = arg if isinstance(arg, tuple) else (() if arg is None else (arg,))
    job_id["id"] = await call(*args)
    for job, ok, msg in early:
        if job == job_id["id"]:
            return ok, msg
    return await done


def run_job(method: str, arg: str | tuple | None = None, progress=None) -> tuple[bool, str]:
    try:
        return asyncio.run(_job(method, arg, progress))
    except Exception as e:  # noqa: BLE001 - bus/service unavailable
        raise ServiceError(f"package service unavailable: {e}") from e


def store_install(app_id: str, name: str = "", progress=None) -> tuple[bool, str]:
    """Install a Flathub app system-wide through the service (StoreInstall). The shell's Apps
    page shows the job as an installing card, the same as a Store install."""
    return run_job("store_install", (app_id, name), progress)


def install(source: str, choice: int | None = None, accept_risk: bool = False, progress=None):
    arg = json.dumps({"src": stage_local(source), "choice": choice, "accept_risk": accept_risk})
    return run_job("install", arg, progress)


async def _call(method: str, *args):
    iface = await lbus.proxy("Packages")
    return await getattr(iface, f"call_{method}")(*args)


def call(method: str, *args):
    try:
        return asyncio.run(_call(method, *args))
    except Exception as e:  # noqa: BLE001
        raise ServiceError(f"package service unavailable: {e}") from e
