"""Regenerate the UI sound effects in shell/qml/Faction/sounds/ (pure stdlib, deterministic).

    python3 shell/tools/make_sounds.py

move   - soft tick when focus moves to another button/tile
select - short rising two-note blip when Select/OK is pressed
back   - the same blip falling, for Back
"""
import math
import struct
import wave
from pathlib import Path

RATE = 48000
OUT = Path(__file__).resolve().parents[1] / "qml" / "Faction" / "sounds"


def env(t, attack, decay):
    a = min(1.0, t / attack) if attack else 1.0
    return a * math.exp(-t / decay)


def tone(dur, f0, f1=None, attack=0.002, decay=0.03, harm=0.0, gain=0.5):
    f1 = f1 or f0
    n = int(dur * RATE)
    out, ph = [], 0.0
    for i in range(n):
        t = i / RATE
        k = t / dur
        f = f0 * (f1 / f0) ** min(1.0, k * 1.6)        # quick glide, then hold
        ph += 2 * math.pi * f / RATE
        s = math.sin(ph) + harm * math.sin(2 * ph)
        out.append(gain * env(t, attack, decay) * s / (1 + harm))
    # 3 ms fade-out so the tail never clicks
    fade = int(0.003 * RATE)
    for i in range(min(fade, n)):
        out[n - 1 - i] *= i / fade
    return out


def mix(*parts):
    """parts = (offset_seconds, samples); returns their sum."""
    n = max(int(off * RATE) + len(p) for off, p in parts)
    buf = [0.0] * n
    for off, p in parts:
        o = int(off * RATE)
        for i, s in enumerate(p):
            buf[o + i] += s
    return buf


def save(name, samples):
    OUT.mkdir(parents=True, exist_ok=True)
    peak = max(1e-9, max(abs(s) for s in samples))
    scale = min(1.0, 0.9 / peak)
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(32767 * s * scale)) for s in samples))


def main():
    save("move", tone(0.045, 2100, 1900, attack=0.0015, decay=0.011, harm=0.15, gain=0.45))
    save("select", mix((0, tone(0.07, 880, 900, decay=0.03, harm=0.2, gain=0.5)),
                       (0.045, tone(0.11, 1320, 1320, decay=0.045, harm=0.2, gain=0.45))))
    save("back", mix((0, tone(0.07, 1100, 1080, decay=0.03, harm=0.2, gain=0.45)),
                     (0.045, tone(0.10, 740, 720, decay=0.04, harm=0.2, gain=0.45))))


if __name__ == "__main__":
    main()
