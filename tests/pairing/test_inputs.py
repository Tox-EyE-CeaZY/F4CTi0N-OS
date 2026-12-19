from faction.pairing import inputs

PROC = '''I: Bus=0019 Vendor=0000 Product=0001 Version=0000
N: Name="Power Button"
S: Sysfs=/devices/LNXSYSTM:00/LNXPWRBN:00/input/input0
H: Handlers=kbd event0

I: Bus=0003 Vendor=05ac Product=0273 Version=0110
N: Name="Apple Inc. Apple Internal Keyboard / Trackpad"
S: Sysfs=/devices/pci0000:00/usb1/1-12/input/input5
H: Handlers=sysrq kbd leds event5

I: Bus=0003 Vendor=05ac Product=8242 Version=0111
N: Name="Apple Computer, Inc. IR Receiver"
S: Sysfs=/devices/pci0000:00/usb4/input/input7
H: Handlers=kbd event7

I: Bus=0006 Vendor=4c4d Product=0001 Version=0001
N: Name="F4CTi0N Remote"
S: Sysfs=/devices/virtual/input/input20
H: Handlers=kbd event20

I: Bus=0003 Vendor=045e Product=0b12 Version=0101
N: Name="Microsoft Xbox Series S|X Controller"
S: Sysfs=/devices/pci0000:00/usb1/1-2/input/input30
H: Handlers=event30 js0
'''


def test_only_real_controller_counts():
    names = [d.name for d in inputs.usable(inputs.parse(PROC))]
    assert names == ["Microsoft Xbox Series S|X Controller"]


def test_internal_counts_when_enabled():
    names = [d.name for d in inputs.usable(inputs.parse(PROC), count_internal=True)]
    assert "Apple Inc. Apple Internal Keyboard / Trackpad" in names
    assert "Apple Computer, Inc. IR Receiver" not in names


def test_bt_touchpad_not_internal():
    d = inputs.InputDevice("Magic Trackpad 2", inputs.BUS_BT, ["mouse0", "event9"], "/x")
    assert inputs.usable([d]) == [d]


def test_scan_missing_file(tmp_path):
    assert inputs.scan(proc=tmp_path / "nope") == []


def test_ir_receiver(tmp_path):
    assert not inputs.has_ir_receiver(tmp_path / "none")
    (tmp_path / "rc0").mkdir()
    assert inputs.has_ir_receiver(tmp_path)
