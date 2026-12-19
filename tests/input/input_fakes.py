from faction.input.events import AbsRange, DeviceInfo, Ev

STICK = AbsRange(-32768, 32767, 128)
TRIG = AbsRange(0, 1023)
HAT = AbsRange(-1, 1)


def xbox(uniq="aa:bb:cc:dd:ee:ff") -> DeviceInfo:
    return DeviceInfo(
        path="/dev/input/event10", name="Xbox Wireless Controller", vendor=0x045E, product=0x0B13,
        bus="bt", uniq=uniq,
        keys=frozenset({"BTN_SOUTH", "BTN_EAST", "BTN_NORTH", "BTN_WEST", "BTN_TL", "BTN_TR",
                        "BTN_MODE", "BTN_START", "BTN_SELECT", "BTN_THUMBL", "BTN_THUMBR"}),
        abs={"ABS_X": STICK, "ABS_Y": STICK, "ABS_RX": STICK, "ABS_RY": STICK,
             "ABS_Z": TRIG, "ABS_RZ": TRIG, "ABS_HAT0X": HAT, "ABS_HAT0Y": HAT},
    )


def apple_ir() -> DeviceInfo:
    return DeviceInfo(
        path="/dev/input/event5", name="Apple Infrared Remote", vendor=0x05AC, product=0x8242, bus="ir",
        keys=frozenset({"KEY_MENU", "KEY_PLAYPAUSE", "KEY_FORWARD", "KEY_BACK", "KEY_VOLUMEUP",
                        "KEY_VOLUMEDOWN", "KEY_ENTER"}),
    )


def onn() -> DeviceInfo:
    return DeviceInfo(
        path="/dev/input/event12", name="onn Remote", vendor=0x0957, product=0x0006, bus="bt",
        uniq="11:22:33:44:55:66",
        keys=frozenset({"KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT", "KEY_SELECT", "KEY_BACK",
                        "KEY_HOMEPAGE", "KEY_VOLUMEUP", "KEY_VOLUMEDOWN", "KEY_MUTE", "KEY_POWER",
                        "KEY_ASSISTANT"}),
    )


def rc_ir() -> DeviceInfo:
    return DeviceInfo(
        path="/dev/input/event7", name="ITE8708 CIR transceiver", vendor=0x1283, product=0x8708, bus="ir",
        keys=frozenset({"KEY_UP", "KEY_DOWN", "KEY_OK"}), msc=frozenset({"MSC_SCAN"}),
    )


def macbook_kbd() -> DeviceInfo:
    letters = {f"KEY_{c}" for c in "QWERTYUIOPASDFGHJKLZXCVBNM"}
    return DeviceInfo(path="/dev/input/event3", name="Apple Inc. Apple Internal Keyboard / Trackpad",
                      vendor=0x05AC, product=0x0273, bus="usb",
                      keys=frozenset(letters | {"KEY_UP", "KEY_ENTER", "KEY_ESC"}))


def usb_kbd() -> DeviceInfo:
    i = macbook_kbd()
    return DeviceInfo(path="/dev/input/event20", name="Logitech USB Keyboard", vendor=0x046D,
                      product=0xC31C, bus="usb", keys=i.keys)


def key(code, v):
    return [Ev("EV_KEY", code, v), Ev("EV_SYN", "SYN_REPORT", 0)]


def absv(code, v):
    return [Ev("EV_ABS", code, v), Ev("EV_SYN", "SYN_REPORT", 0)]
