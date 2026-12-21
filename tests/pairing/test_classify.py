from faction.pairing import classify as c


def test_icon_wins():
    assert c.classify({"Icon": "input-gaming", "Name": "Whatever"}) == c.GAMEPAD


def test_class_of_device():
    assert c.classify({"Class": 0x002508}) == c.GAMEPAD      # DualShock 4 / DualSense
    assert c.classify({"Class": 0x00250C}) == c.REMOTE       # peripheral / remote control
    assert c.classify({"Class": 0x002540}) == c.KEYBOARD
    assert c.classify({"Class": 0x002580}) == c.MOUSE
    assert c.classify({"Class": 0x240404}) == c.AUDIO        # headset
    assert c.classify({"Class": 0x5A020C}) == c.PHONE        # smartphone


def test_appearance():
    assert c.classify({"Appearance": 0x03C4}) == c.GAMEPAD   # Xbox Series controller (BLE)
    assert c.classify({"Appearance": 0x03C1}) == c.KEYBOARD
    assert c.classify({"Appearance": 0x0180}) == c.REMOTE
    assert c.classify({"Appearance": 0x0941}) == c.AUDIO     # earbud
    assert c.classify({"Appearance": 0x0040}) == c.PHONE


def test_names():
    assert c.classify({"Name": "Xbox Wireless Controller"}) == c.GAMEPAD
    assert c.classify({"Name": "Siri Remote"}) == c.REMOTE
    assert c.classify({"Name": "onn Voice Remote"}) == c.REMOTE
    assert c.classify({"Name": "AirPods Pro"}) == c.AUDIO


def test_uuid_fallbacks():
    assert c.classify({"UUIDs": ["0000110b-0000-1000-8000-00805f9b34fb"]}) == c.AUDIO
    assert c.classify({"UUIDs": ["00001812-0000-1000-8000-00805f9b34fb"]}) == c.REMOTE
    assert c.classify({}) == c.OTHER


def test_never_auto_sets_disjoint():
    assert not (c.AUTO_KINDS & c.NEVER_AUTO)


def test_pairing_mode_flags():
    assert c.in_pairing_mode({})
    assert c.in_pairing_mode({"AdvertisingFlags": bytes([0x06])})
    assert not c.in_pairing_mode({"AdvertisingFlags": bytes([0x04])})


def test_siri_remote_advertising_its_serial():
    props = {"Name": "C07TQ1ABJ1GQ", "ManufacturerData": {0x004C: b"\x01"},
             "UUIDs": ["00001812-0000-1000-8000-00805f9b34fb"], "Icon": "phone"}
    assert c.classify(props) == c.REMOTE
    assert c.display_name(props) == "Apple TV Remote"
    iphone = {"Name": "iPhone", "ManufacturerData": {0x004C: b"\x10"}}
    assert not c.is_siri_remote(iphone) and c.display_name(iphone) == "iPhone"
