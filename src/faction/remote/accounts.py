"""Profiles for the phone UI via org.faction.Accounts (system bus, docs/USERS.md §5).

Phones pair to the TV, not to a profile. They can see the active profile and request a switch;
the PIN (if any) is typed on the phone when the greeter's PIN field opens the OSK.
"""
import json
import logging

from faction.common import bus as lbus

log = logging.getLogger("faction.remote.accounts")
_PUBLIC = ("user", "name", "avatar", "accent", "has_pin", "guest")


def public_profile(p: dict) -> dict:
    return {k: p[k] for k in _PUBLIC if k in p}


class Accounts:
    """No-op implementation (no profiles service). Also the interface the hub uses."""

    async def list_profiles(self) -> list[dict]:
        return []

    async def active(self) -> str:
        return ""

    async def request_switch(self, user: str) -> bool:
        return False

    async def snapshot(self) -> dict:
        """{"t":"profiles","active":user,"profiles":[...public fields...]} for phones."""
        try:
            profiles = [public_profile(p) for p in await self.list_profiles() if isinstance(p, dict)]
            active = await self.active()
        except Exception as e:
            log.warning("profiles unavailable: %s", e)
            profiles, active = [], ""
        return {"t": "profiles", "active": active, "profiles": profiles}


class DBusAccounts(Accounts):
    def __init__(self, bus):
        self._bus = bus
        self._iface = None

    async def _acc(self):
        if self._iface is None:
            try:
                self._iface = await lbus.proxy("Accounts", self._bus)
            except Exception as e:
                log.info("org.faction.Accounts unavailable: %s", e)
                return None
        return self._iface

    async def list_profiles(self):
        acc = await self._acc()
        if not acc:
            return []
        data = json.loads(await acc.call_list_profiles())
        return data if isinstance(data, list) else []

    async def active(self):
        acc = await self._acc()
        if not acc:
            return ""
        raw = await acc.call_active_profile()
        try:  # contract says s; accept a bare user name or a JSON object with "user"
            v = json.loads(raw)
            return v.get("user", "") if isinstance(v, dict) else str(v)
        except ValueError:
            return raw

    async def request_switch(self, user):
        acc = await self._acc()
        if not acc:
            return False
        try:
            await acc.call_request_switch(user)
            return True
        except Exception as e:
            log.warning("RequestSwitch(%s) failed: %s", user, e)
            self._iface = None
            return False
