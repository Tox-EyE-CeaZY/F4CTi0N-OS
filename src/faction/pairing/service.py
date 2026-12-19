"""org.faction.Pairing D-Bus interface (docs/IPC.md)."""
from dbus_fast.service import ServiceInterface, method, signal

from .manager import PairingManager


class PairingInterface(ServiceInterface):
    def __init__(self, mgr: PairingManager):
        super().__init__("org.faction.Pairing")
        self.mgr = mgr
        mgr.on_state = self.StateChanged
        mgr.on_paired = self.Paired
        mgr.on_failed = self.PairFailed
        mgr.on_code = self.PasskeyRequested

    @method()
    async def StartSeeking(self, reason: "s") -> None:  # noqa: N802,F821
        await self.mgr.start_seeking(reason or "user")

    @method()
    async def StopSeeking(self) -> None:  # noqa: N802
        await self.mgr.stop_seeking()

    @method()
    async def Pair(self, address: "s") -> "b":  # noqa: N802,F821
        return await self.mgr.pair_address(address)

    @method()
    async def Forget(self, address: "s") -> None:  # noqa: N802,F821
        await self.mgr.forget(address)

    @method()
    def State(self) -> "s":  # noqa: N802,F821
        return self.mgr.state_json()

    @signal()
    def StateChanged(self, state_json) -> "s":  # noqa: N802,F821
        return state_json

    @signal()
    def Paired(self, address, name, kind) -> "sss":  # noqa: N802,F821
        return [address, name, kind]

    @signal()
    def PairFailed(self, address, reason) -> "ss":  # noqa: N802,F821
        return [address, reason]

    # Extension to IPC.md: keyboards need the user to type a code shown on the TV.
    @signal()
    def PasskeyRequested(self, address, name, code) -> "sss":  # noqa: N802,F821
        return [address, name, code]
