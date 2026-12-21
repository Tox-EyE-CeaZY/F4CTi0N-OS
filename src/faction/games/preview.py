"""One in-memory thumbnail per running app. Never capture the desktop or shell."""
from __future__ import annotations

import base64
from io import BytesIO
import logging

log = logging.getLogger(__name__)


def _thumbnail(data, width, height):
    from PIL import Image

    image = Image.frombytes("RGB", (width, height), data, "raw", "BGRX")
    image.thumbnail((640, 360), Image.Resampling.BILINEAR)
    if not image.getbbox():
        return ""
    buf = BytesIO()
    image.save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def capture(display_name, appid, excluded):
    """Read a mapped Xwayland client tagged for this app before gamescope changes focus."""
    try:
        from Xlib import X, display, error

        connection = display.Display(display_name)
        try:
            tag = connection.intern_atom("STEAM_GAME", only_if_exists=True)
            if not tag:
                return ""
            candidates = []
            for window in reversed(connection.screen().root.query_tree().children):
                if window.id in excluded:
                    continue
                try:
                    value = window.get_property(tag, X.AnyPropertyType, 0, 1)
                    if not value or not len(value.value) or value.value[0] != appid:
                        continue
                    if window.get_attributes().map_state != X.IsViewable:
                        continue
                    geo = window.get_geometry()
                    if geo.depth in (24, 32) and 240 <= geo.width <= 5120 and 135 <= geo.height <= 2880:
                        candidates.append((geo.width * geo.height, window, geo))
                except error.XError:
                    continue  # transient popup closed
            if candidates:
                _, window, geo = max(candidates, key=lambda c: c[0])
                frame = window.get_image(0, 0, geo.width, geo.height, X.ZPixmap, 0xffffffff)
                if frame:
                    return _thumbnail(frame.data, geo.width, geo.height)
        finally:
            connection.close()
    except Exception:
        log.debug("App preview unavailable", exc_info=True)
    return ""
