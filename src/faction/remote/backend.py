"""Where phone input ends up: org.faction.Input (faction-inputd) on the system bus.
uinput reaches whichever profile is active, so nothing here is per-user.

The contract in docs/IPC.md has InjectAction / InjectText / InjectPointer. For keys, clicks and
scroll we call the optional methods InjectKey(s) / InjectButton(s) / InjectScroll(ii) when inputd
exports them, and otherwise fall back to the closest base-contract call.
"""
import logging

from faction.common import bus as lbus

log = logging.getLogger("faction.remote.backend")

# Editing keys a phone keyboard can send (REMOTE-API {"t":"key"}).
KEYS = ("BackSpace", "Enter", "Tab", "Escape", "Delete", "Left", "Right", "Up", "Down",
        "Home", "End", "PageUp", "PageDown", "space")
# Fallbacks when inputd has no InjectKey: control characters via InjectText, arrows via actions.
_KEY_TEXT = {"BackSpace": "\b", "Enter": "\n", "Tab": "\t", "Escape": "\x1b", "Delete": "\x7f",
             "space": " "}
_KEY_ACTION = {"Left": "left", "Right": "right", "Up": "up", "Down": "down"}
BUTTONS = ("left", "right", "middle")


class InputBackend:
    """Interface + no-op implementation (logs only). Used when D-Bus is unavailable."""

    async def action(self, action: str) -> None:
        log.info("action %s", action)

    async def text(self, text: str) -> None:
        log.info("text %r", text)

    async def key(self, key: str) -> None:
        log.info("key %s", key)

    async def pointer(self, dx: int, dy: int) -> None:
        log.debug("pointer %d %d", dx, dy)

    async def click(self, button: str) -> None:
        log.info("click %s", button)

    async def scroll(self, dx: int, dy: int) -> None:
        log.debug("scroll %d %d", dx, dy)


class DBusInputBackend(InputBackend):
    def __init__(self, bus, on_action=None):
        self._bus = bus
        self._iface = None
        self._on_action = on_action  # callback(action, device_id) for local "subscribe" clients

    async def _input(self):
        if self._iface is None:
            try:
                self._iface = await lbus.proxy("Input", self._bus)
                if self._on_action:
                    self._iface.on_action(self._on_action)
            except Exception as e:  # inputd not up yet: retry on next call
                log.warning("org.faction.Input unavailable: %s", e)
                return None
        return self._iface

    async def _call(self, method: str, *args) -> bool:
        iface = await self._input()
        fn = getattr(iface, "call_" + method, None) if iface else None
        if fn is None:
            return False
        try:
            await fn(*args)
            return True
        except Exception as e:
            log.warning("Input.%s failed: %s", method, e)
            self._iface = None
            return False

    async def connect(self) -> None:
        await self._input()

    async def action(self, action):
        await self._call("inject_action", action)

    async def text(self, text):
        # inputd types ASCII only (US layout via uinput). Non-ASCII reaches the field only when a
        # local OSK owner (browser overlay) takes the text over the socket.
        await self._call("inject_text", text)

    async def key(self, key):
        if await self._call("inject_key", key):
            return
        if key in _KEY_ACTION:
            await self._call("inject_action", _KEY_ACTION[key])
        elif key in _KEY_TEXT:
            await self._call("inject_text", _KEY_TEXT[key])
        else:
            log.info("key %s needs Input.InjectKey (not exported by inputd)", key)

    async def pointer(self, dx, dy):
        await self._call("inject_pointer", dx, dy)

    async def click(self, button):
        if not await self._call("inject_button", button):
            await self._call("inject_action", "menu" if button == "right" else "select")

    async def scroll(self, dx, dy):
        if await self._call("inject_scroll", dx, dy):
            return
        # Wheel convention (matches inputd InjectScroll): positive dy = up. The phone sends finger
        # deltas, so dragging down scrolls up (natural scrolling).
        for _ in range(min(abs(dy), 10)):
            await self._call("inject_action", "up" if dy > 0 else "down")
        for _ in range(min(abs(dx), 10)):
            await self._call("inject_action", "right" if dx > 0 else "left")
