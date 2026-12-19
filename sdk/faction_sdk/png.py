"""Minimal PNG writer/reader (stdlib only) for placeholder art and size checks."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def gradient(path: Path, w: int, h: int, c1=(64, 120, 255), c2=(170, 80, 255), radius: int = 0) -> None:
    """Diagonal gradient RGBA PNG, optionally with rounded corners."""
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            t = (x / max(w - 1, 1) + y / max(h - 1, 1)) / 2
            a = 255
            if radius:
                cx = radius if x < radius else (w - 1 - radius if x > w - 1 - radius else x)
                cy = radius if y < radius else (h - 1 - radius if y > h - 1 - radius else y)
                if (x - cx) ** 2 + (y - cy) ** 2 > radius ** 2:
                    a = 0
            rows += bytes((int(c1[0] + (c2[0] - c1[0]) * t), int(c1[1] + (c2[1] - c1[1]) * t),
                           int(c1[2] + (c2[2] - c1[2]) * t), a))
    data = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    data += _chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + _chunk(b"IEND", b"")
    Path(path).write_bytes(data)


def size(path: Path) -> tuple[int, int] | None:
    """(width, height) of a PNG or JPEG, or None."""
    b = Path(path).read_bytes()[:64 * 1024]
    if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) >= 24:
        return struct.unpack(">II", b[16:24])
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            marker = b[i + 1]
            seg = struct.unpack(">H", b[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 + seg
    return None
