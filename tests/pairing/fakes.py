"""In-memory stand-in for bluez.BlueZ."""
from faction.pairing.bluez import BluezError


class FakeBT:
    def __init__(self, fail=()):
        self.adapter = "/org/bluez/hci0"
        self.devices = {}
        self.on_device = self.on_removed = self.on_adapter = lambda *a: None
        self.discovering = False
        self.paired, self.removed, self.fail = [], [], set(fail)

    def see(self, n, addr, rssi, **props):
        path = f"/org/bluez/hci0/dev_{n}"
        d = self.devices.setdefault(path, {"Address": addr})
        d.update(props, RSSI=rssi)
        self.on_device(path, d)
        return path

    async def power_on(self): pass
    async def start_discovery(self): self.discovering = True
    async def stop_discovery(self): self.discovering = False

    async def pair(self, path):
        if path in self.fail:
            raise BluezError("org.bluez.Error.AuthenticationFailed")
        self.paired.append(path)
        self.devices[path]["Paired"] = True

    async def remove(self, path):
        self.removed.append(path)
