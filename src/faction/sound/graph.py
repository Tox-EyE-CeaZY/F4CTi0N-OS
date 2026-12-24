"""The PipeWire filter that levels and equalizes all sound (see src/faction/sound/__init__.py).

One filter-chain, inserted by WirePlumber in front of whatever output is in use ("smart filter"),
so every app's sound goes through it and the default output and its volume stay as they are:

    preamp -> 10-band EQ -> slow leveler -> fast catch -> limiter -> output

- Slow leveler: measures loudness over 3 s (EBU R128 short-term) and turns the sound up or down
  toward a target, within a range. Evens out quiet shows vs loud ads and apps.
- Fast catch: measures over 0.4 s (momentary) after the slow stage and only turns down, when
  something is clearly louder than the target (an ad or explosion right after a quiet scene).
- Limiter: keeps peaks under -1 dBFS so boosts and EQ never clip. FFmpeg's alimiter where
  PipeWire's FFmpeg filter plugin is installed (Bazzite ships it), else a hard ceiling.

Only PipeWire's own filter plugins are used (builtin, ebur128, ffmpeg): no extra packages.
The graph's shape never changes; modes and EQ are control values, so changes apply live
(`pw-cli set-param`) without a gap in the sound.
"""
from __future__ import annotations

import math

NODE = "faction.sound"
IN_NODE = "faction.sound.in"
OUT_NODE = "faction.sound.out"

EQ_FREQS = (31.0, 62.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0)
EQ_Q = 1.41            # one octave per band: neighbours overlap smoothly
EQ_MAX_DB = 12.0

# Leveling modes: slow target (LUFS) and range (dB), fast catch target and range (dB).
LEVELING = {
    "off":    None,
    "normal": {"target": -18.0, "boost": 10.0, "cut": -12.0, "catch_over": 3.0, "catch_cut": -20.0},
    "night":  {"target": -20.0, "boost": 12.0, "cut": -15.0, "catch_over": 0.0, "catch_cut": -24.0},
}
LIMIT_DB = -1.0
CHANNELS = ("L", "R")


def db(v: float) -> float:
    return 10.0 ** (v / 20.0)


def clamp_db(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(v):
        return 0.0
    return max(-EQ_MAX_DB, min(EQ_MAX_DB, v))


def controls(leveling: str, eq_on: bool, gains) -> dict[str, float]:
    """Every live control value for a mode + EQ, as "node:Port" -> value."""
    gains = [clamp_db(g) for g in (list(gains or []) + [0.0] * 10)[:10]] if eq_on else [0.0] * 10
    pre = -max(0.0, *gains)           # headroom for boosted bands, so the limiter rarely works
    c: dict[str, float] = {}
    for ch in CHANNELS:
        c[f"pre{ch}:Mult"] = db(pre)
        for i, g in enumerate(gains):
            c[f"eq{ch}{i + 1}:Gain"] = g
    m = LEVELING.get(leveling)
    if m:
        c.update({"slowGain:Target LUFS": m["target"], "slowClamp:Min": db(m["cut"]),
                  "slowClamp:Max": db(m["boost"]),
                  "catchGain:Target LUFS": m["target"] + m["catch_over"],
                  "catchClamp:Min": db(m["catch_cut"]), "catchClamp:Max": 1.0})
    else:   # meters keep running (cheap) but both gains are pinned at 1
        c.update({"slowGain:Target LUFS": -18.0, "slowClamp:Min": 1.0, "slowClamp:Max": 1.0,
                  "catchGain:Target LUFS": -18.0, "catchClamp:Min": 1.0, "catchClamp:Max": 1.0})
    return c


def _fmt(v) -> str:
    return f"{v:.6g}" if isinstance(v, float) else str(v)


def _node(type_: str, name: str, label: str, ctl: dict | None = None, extra: str = "") -> str:
    s = f'{{ type = {type_} name = {name} label = {label}{extra}'
    if ctl:
        s += " control = { " + " ".join(f'"{k}" = {_fmt(v)}' for k, v in ctl.items()) + " }"
    return s + " }"


def render(values: dict[str, float], limiter: str = "ffmpeg") -> str:
    """The whole pipewire config for `pipewire -c` (a private filter process)."""
    def ctl(node: str) -> dict:
        return {k.split(":", 1)[1]: v for k, v in values.items() if k.split(":", 1)[0] == node}

    nodes, links = [], []
    for ch in CHANNELS:
        nodes.append(_node("builtin", f"pre{ch}", "linear", ctl(f"pre{ch}")))
        prev = f"pre{ch}:Out"
        for i, f in enumerate(EQ_FREQS, 1):
            nodes.append(_node("builtin", f"eq{ch}{i}", "bq_peaking",
                               {"Freq": f, "Q": EQ_Q, **ctl(f"eq{ch}{i}")}))
            links.append((prev, f"eq{ch}{i}:In"))
            prev = f"eq{ch}{i}:Out"
        links.append((prev, f"slowMeter:In F{ch}"))

    for stage, meter_out in (("slow", "Shortterm LUFS"), ("catch", "Momentary LUFS")):
        nodes += [_node("ebur128", f"{stage}Meter", "ebur128"),
                  _node("ebur128", f"{stage}Gain", "lufs2gain", ctl(f"{stage}Gain")),
                  _node("builtin", f"{stage}Clamp", "clamp", ctl(f"{stage}Clamp"))]
        links += [(f"{stage}Meter:{meter_out}", f"{stage}Gain:LUFS"),
                  (f"{stage}Gain:Gain", f"{stage}Clamp:Control")]
        for ch in CHANNELS:
            nodes.append(_node("builtin", f"{stage}Vol{ch}", "linear"))
            links += [(f"{stage}Clamp:Notify", f"{stage}Vol{ch}:Mult"),
                      (f"{stage}Meter:Out F{ch}", f"{stage}Vol{ch}:In")]
    for ch in CHANNELS:
        links.append((f"slowVol{ch}:Out", f"catchMeter:In F{ch}"))

    if limiter == "ffmpeg":
        nodes.append(_node("ffmpeg", "limit",
                           f'"[in_stereo]alimiter=limit={db(LIMIT_DB):.4f}:attack=5:release=50:'
                           f'level=disabled[out_stereo]"', extra=" plugin = filtergraph"))
        for i, ch in enumerate(CHANNELS):
            links.append((f"catchVol{ch}:Out", f"limit:in_stereo_{i}"))
        outputs = ["limit:out_stereo_0", "limit:out_stereo_1"]
    else:   # hard ceiling: crude, but nothing ever wraps or blasts past 0 dBFS
        for ch in CHANNELS:
            nodes.append(_node("builtin", f"limit{ch}", "clamp",
                               {"Min": -db(LIMIT_DB), "Max": db(LIMIT_DB)}))
            links.append((f"catchVol{ch}:Out", f"limit{ch}:In"))
        outputs = ["limitL:Out", "limitR:Out"]

    link_txt = "\n".join(f'          {{ output = "{a}" input = "{b}" }}' for a, b in links)
    node_txt = "\n".join("          " + n for n in nodes)
    return f"""# Generated by faction.sound; rewritten on every change. Do not edit.
context.properties = {{ log.level = 2 }}
context.spa-libs = {{
  audio.convert.* = audioconvert/libspa-audioconvert
  support.*       = support/libspa-support
}}
context.modules = [
  {{ name = libpipewire-module-rt flags = [ ifexists nofail ] }}
  {{ name = libpipewire-module-protocol-native }}
  {{ name = libpipewire-module-client-node }}
  {{ name = libpipewire-module-adapter }}
  {{ name = libpipewire-module-filter-chain
    args = {{
      node.description = "F4CTi0N sound"
      media.name       = "F4CTi0N sound"
      filter.graph = {{
        nodes = [
{node_txt}
        ]
        links = [
{link_txt}
        ]
        inputs  = [ "preL:In" "preR:In" ]
        outputs = [ {" ".join(f'"{o}"' for o in outputs)} ]
      }}
      audio.channels = 2
      audio.position = [ FL FR ]
      capture.props = {{
        node.name        = "{IN_NODE}"
        media.class      = Audio/Sink
        filter.smart     = true
        filter.smart.name = "{NODE}"
      }}
      playback.props = {{
        node.name    = "{OUT_NODE}"
        node.passive = true
      }}
    }}
  }}
]
"""


def params_pod(values: dict[str, float]) -> str:
    """Props for `pw-cli set-param faction.sound.in Props <pod>` (live change, no gap)."""
    return "{ params = [ " + " ".join(f'"{k}" {_fmt(float(v))}' for k, v in values.items()) + " ] }"
