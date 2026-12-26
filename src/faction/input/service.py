"""org.faction.Input on the system bus (docs/IPC.md, docs/USERS.md §4). dbus-fast.

Beyond IPC.md (additive): signal Button(button, device_id) for gamepads (a b x y lb rb up down
left right guide start select; press only, emitted in every mode). Methods InjectKey(s)->b, InjectClick(s)/InjectButton(s) (left|right|middle), InjectScroll(ii), Mode()->s,
ReloadProfiles(), ListActions()->s, Bindings(device_id)->s,
StartLearnSkipping(action, device_id, skip_codes_json)->b + signal LearnSkipped(action, device_id, code)
for the one-sweep button setup. In learn mode a button held >= 0.8 s is bound as a long press
only; Learned then reports its code as "hold:<code>". Action strings may also be "swipe:<dir>" and "launch:<app id>".
Every Action carries the stable device_id, so the greeter can sign in the profile linked to the
controller whose Guide button was pressed (USERS.md §3).
"""
import json
import logging

from dbus_fast.service import ServiceInterface, method, signal

log = logging.getLogger(__name__)


class InputInterface(ServiceInterface):
    def __init__(self, core=None):
        super().__init__("org.faction.Input")
        self.core = core

    def emit(self, name: str, *args) -> None:
        fn = getattr(self, name, None)
        if fn is None:
            return
        try:
            fn(*args)
        except Exception as e:          # never let a signal failure break input
            log.debug("signal %s failed: %s", name, e)

    # ---- methods
    @method()
    def ListDevices(self) -> "s":
        return json.dumps(self.core.list_devices())

    @method()
    def StartLearn(self, action: "s", device_id: "s") -> "b":
        return self.core.start_learn(action, device_id)

    @method()
    def StartLearnSkipping(self, action: "s", device_id: "s", skip_codes_json: "s") -> "b":
        """StartLearn for the setup sweep: a tap on a button in skip_codes_json (JSON list of
        codes as Learned reports them) binds nothing and signals LearnSkipped."""
        try:
            codes = [str(c) for c in json.loads(skip_codes_json or "[]")]
        except (ValueError, TypeError):
            codes = []
        return self.core.start_learn(action, device_id, codes)

    @method()
    def CancelLearn(self):
        self.core.cancel_learn()

    @method()
    def ResetDevice(self, device_id: "s"):
        self.core.reset_device(device_id)

    @method()
    def SetProfile(self, profile: "s"):
        self.core.set_mode(profile)

    @method()
    def SetTouchPointer(self, on: "b"):
        """The app in front wants a mouse: touch surfaces (Siri Remote) move the pointer."""
        self.core.set_touch_pointer(on)

    @method()
    def TouchPointer(self) -> "b":
        return self.core.touch_pointer

    @method()
    def SetMouseMode(self, on: "b"):
        """Mouse mode on any screen: arrows / sticks / touch move a cursor, OK clicks."""
        self.core.set_mouse(on, "api")

    @method()
    def SetScreenSize(self, width: "i", height: "i"):
        """Cursor bounds for edge scrolling in mouse mode (the shell sends its screen size)."""
        self.core.set_screen(width, height)

    @method()
    def EndMouseMode(self):
        """The shell ends it when the app in front changes: no toast (source "auto")."""
        self.core.set_mouse(False, "auto")

    @method()
    def ToggleMouseMode(self):
        self.core.toggle_mouse("api")

    @method()
    def MouseMode(self) -> "b":
        return self.core.mouse

    @method()
    def Mode(self) -> "s":
        return self.core.mode

    @method()
    def Held(self) -> "as":
        """Actions a remote or pad is holding down right now. The shell asks when a key keeps
        repeating, to tell a real hold from a key-up the display server lost."""
        return self.core.held_actions()

    @method()
    def InjectAction(self, action: "s"):
        self.core.inject_action(action)

    @method()
    def InjectText(self, text: "s"):
        self.core.inject_text(text)

    @method()
    def InjectKey(self, key: "s") -> "b":
        return self.core.inject_key(key)

    @method()
    def InjectPointer(self, dx: "i", dy: "i"):
        self.core.inject_pointer(dx, dy)

    @method()
    def InjectClick(self, button: "s"):
        self.core.inject_click(button)

    @method()
    def InjectButton(self, button: "s"):
        self.core.inject_click(button)

    @method()
    def InjectScroll(self, dx: "i", dy: "i"):
        self.core.inject_scroll(dx, dy)

    @method()
    def ListActions(self) -> "s":
        from .core import action_catalog
        return json.dumps(action_catalog())

    @method()
    def Bindings(self, device_id: "s") -> "s":
        return json.dumps(self.core.bindings(device_id))

    @method()
    def ReloadProfiles(self):
        self.core.reload_profiles()

    # ---- signals
    @signal()
    def Action(self, action, device_id) -> "ss":
        return [action, device_id]

    @signal()
    def Button(self, button, device_id) -> "ss":
        return [button, device_id]

    @signal()
    def Unbound(self, device_id, code) -> "ss":
        """A button with no binding was pressed; shell may offer to program it (StartLearn)."""
        return [device_id, code]

    @signal()
    def DevicesChanged(self, devices_json) -> "s":
        return devices_json

    @signal()
    def Learned(self, action, device_id, code) -> "sss":
        return [action, device_id, code]

    @signal()
    def LearnSkipped(self, action, device_id, code) -> "sss":
        return [action, device_id, code]

    @signal()
    def MouseModeChanged(self, on, source, hint) -> "bss":
        """source: device id that toggled it, "api", or "auto" (shell ended it on app change).
        hint: how that device toggles it, e.g. "hold Play/Pause" ("" if it has no button for it)."""
        return [on, source, hint]

    @signal()
    def NoInputDevices(self):
        return None

    @signal()
    def InputDeviceAvailable(self):
        return None
