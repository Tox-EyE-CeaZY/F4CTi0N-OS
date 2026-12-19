import json
import input_fakes as fakes


def test_builtin_profiles_valid(store):
    for pid in store.raw:
        p = store.flatten(pid)
        from faction.common.actions import ACTIONS
        for sec in ("keys", "scancodes"):
            for code, a in (p.get(sec) or {}).items():
                assert a in ACTIONS or a.startswith("launch:"), (pid, code, a)
        for a, rule in (p.get("hold") or {}).items():
            assert a in ACTIONS and rule["action"] in ACTIONS


def test_matching(store):
    assert store.match(fakes.xbox(), "gamepad") == "xbox"
    assert store.match(fakes.apple_ir(), "ir") == "apple-ir"
    assert store.match(fakes.onn(), "remote") == "onn-remote"
    assert store.match(fakes.rc_ir(), "ir") == "generic-remote"
    assert store.match(fakes.usb_kbd(), "keyboard") == "generic-keyboard"


def test_extends_and_learned_override(store):
    info = fakes.xbox()
    p = store.resolve(info, "gamepad")
    assert p["keys"]["BTN_SOUTH"] == "select" and "ABS_HAT0X" in p["axes"]
    store.bind(info.id, "BTN_SOUTH", "back")
    store.bind(info.id, "scan:0x1E3B", "up")
    p = store.resolve(info, "gamepad")
    assert p["keys"]["BTN_SOUTH"] == "back"
    assert p["scancodes"]["0x1e3b"] == "up"
    assert json.loads(store.learned_path(info.id).read_text())["keys"]["BTN_SOUTH"] == "back"
    store.reset(info.id)
    assert store.resolve(info, "gamepad")["keys"]["BTN_SOUTH"] == "select"
