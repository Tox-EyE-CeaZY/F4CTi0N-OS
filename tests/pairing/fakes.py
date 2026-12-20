"""In-memory stand-in for bluez.BlueZ."""
from faction.pairing.bluez import BluezError


class FakeBT:
    def __init__(self, fail=(), connect_fail=()):
        self.adapter = "/org/bluez/hci0"
        self.devices = {}
        self.on_device = self.on_removed = self.on_adapter = lambda *a: None
        self.discovering = False
        self.paired, self.removed, self.fail = [], [], set(fail)
        self.connect_fail = set(connect_fail)
        self.powered = []

    def see(self, n, addr, rssi, **props):
        path = f"/org/bluez/hci0/dev_{n}"
        d = self.devices.setdefault(path, {"Address": addr})
        d.update(props, RSSI=rssi)
        self.on_device(path, d)
        return path

    async def power_on(self, pairable=True): self.powered.append(pairable)
    async def start_discovery(self): self.discovering = True
    async def stop_discovery(self): self.discovering = False

    async def pair(self, path):
        if path in self.fail:
            raise BluezError("org.bluez.Error.AuthenticationFailed")
        self.paired.append(path)
        self.devices[path]["Paired"] = True
        if path in self.connect_fail:
            e = BluezError("org.bluez.Error.Failed", "br-connection-profile-unavailable")
            e.bonded = True
            raise e

    async def remove(self, path):
        self.removed.append(path)
