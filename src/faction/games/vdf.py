"""Valve KeyValues parsers: text VDF/ACF and binary VDF (shortcuts.vdf). Keys are lower-cased."""
from __future__ import annotations

import struct


def loads(text: str) -> dict:
    """Parse text VDF (libraryfolders.vdf, appmanifest_*.acf)."""
    toks = _tokens(text)
    root: dict = {}
    stack = [root]
    key = None
    for kind, val in toks:
        if kind == "{":
            if key is None:
                continue
            child: dict = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        elif kind == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif key is None:
            key = val.lower()
        else:
            stack[-1][key] = val
            key = None
    return root


def _tokens(text: str):
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c in "{}":
            yield c, c
            i += 1
        elif c == '"':
            i += 1
            buf = []
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    buf.append({"n": "\n", "t": "\t", "\\": "\\", '"': '"'}.get(nxt, "\\" + nxt))
                    i += 2
                else:
                    buf.append(text[i])
                    i += 1
            i += 1
            yield "s", "".join(buf)
        elif c == "[":  # conditional like [$WIN32]
            j = text.find("]", i)
            i = n if j < 0 else j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '{}"':
                j += 1
            yield "s", text[i:j]
            i = j


def dumps(d: dict, indent: int = 0) -> str:
    """Serialize a dict to text VDF (tab-indented, Steam style)."""
    out = []
    pad = "\t" * indent
    for k, v in d.items():
        ek = str(k).replace("\\", "\\\\").replace('"', '\\"')
        if isinstance(v, dict):
            out.append(f'{pad}"{ek}"\n{pad}{{\n{dumps(v, indent + 1)}{pad}}}\n')
        else:
            ev = str(v).replace("\\", "\\\\").replace('"', '\\"')
            out.append(f'{pad}"{ek}"\t\t"{ev}"\n')
    return "".join(out)


_END, _MAP, _STR, _INT, _FLOAT, _PTR, _WSTR, _COLOR, _U64, _END2 = 8, 0, 1, 2, 3, 4, 5, 6, 7, 11


def binary_loads(data: bytes) -> dict:
    """Parse binary VDF (userdata/<id>/config/shortcuts.vdf)."""
    pos = 0

    def cstr() -> str:
        nonlocal pos
        end = data.index(b"\x00", pos)
        s = data[pos:end].decode("utf-8", "replace")
        pos = end + 1
        return s

    def node() -> dict:
        nonlocal pos
        out: dict = {}
        while pos < len(data):
            t = data[pos]
            pos += 1
            if t in (_END, _END2):
                return out
            k = cstr().lower()
            if t == _MAP:
                out[k] = node()
            elif t == _STR:
                out[k] = cstr()
            elif t in (_INT, _PTR, _COLOR):
                out[k] = struct.unpack_from("<i", data, pos)[0]
                pos += 4
            elif t == _FLOAT:
                out[k] = struct.unpack_from("<f", data, pos)[0]
                pos += 4
            elif t == _U64:
                out[k] = struct.unpack_from("<Q", data, pos)[0]
                pos += 8
            else:
                raise ValueError(f"unknown binary vdf type {t} at {pos - 1}")
        return out

    return node()
