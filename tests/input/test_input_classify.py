from faction.input.classify import classify, is_usable
from faction.input.events import DeviceInfo
from faction.input import siri
import input_fakes as fakes


def test_kinds():
    assert classify(fakes.xbox()) == "gamepad"
    assert classify(fakes.apple_ir()) == "ir"
    assert classify(fakes.onn()) == "remote"
    assert classify(fakes.rc_ir()) == "ir"
    assert classify(fakes.usb_kbd()) == "keyboard"
    assert classify(siri.device_info("aa:bb")) == "remote"
    assert classify(DeviceInfo(path="x", name="F4CTi0N Remote")) == "self"
    assert classify(DeviceInfo(path="x", name="Power Button", keys=frozenset({"KEY_POWER"}))) == "other"
    assert classify(DeviceInfo(path="x", name="Sony Interactive Entertainment DualSense Wireless Controller Motion Sensors")) == "other"


def test_broken_macbook_keyboard_does_not_count_as_usable():
    k = fakes.macbook_kbd()
    assert classify(k) == "keyboard"
    assert not is_usable(k, "keyboard")
    assert is_usable(fakes.usb_kbd(), "keyboard")


def test_no_node_of_the_macbook_keyboard_counts_as_a_remote():
    # The internal keyboard/trackpad exposes several nodes; one has arrow/OK keys but no letters.
    nav = DeviceInfo(path="x", name="Apple Inc. Apple Internal Keyboard / Trackpad", bus="usb",
                     keys=frozenset({"KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT", "KEY_ENTER"}))
    assert classify(nav) == "remote"
    assert not is_usable(nav, "remote")
    assert is_usable(fakes.onn(), "remote") and is_usable(fakes.xbox(), "gamepad")
    assert is_usable(fakes.apple_ir(), "ir")


def test_stable_id():
    assert fakes.xbox().id == fakes.xbox().id == "bt-045e:0b13-aa-bb-cc-dd-ee-ff"
