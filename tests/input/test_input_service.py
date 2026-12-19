import pytest

pytest.importorskip("dbus_fast")

from faction.input.core import InputCore            # noqa: E402
from faction.input.emitter import RecordingEmitter  # noqa: E402
from faction.input.service import InputInterface    # noqa: E402


def test_interface_introspects_with_ipc_members(store):
    iface = InputInterface(InputCore(RecordingEmitter(), store))
    members = {m.name for m in iface.introspect().methods} | {s.name for s in iface.introspect().signals}
    for name in ("ListDevices", "StartLearn", "CancelLearn", "ResetDevice", "SetProfile", "InjectAction",
                 "InjectText", "InjectPointer", "InjectKey", "InjectButton", "InjectScroll", "Action", "DevicesChanged", "Learned", "NoInputDevices",
                 "InputDeviceAvailable", "Button", "ListActions", "Bindings", "Unbound"):
        assert name in members
