"""Generate boot-animation assets (wings + logo). Run: python3 image/plymouth/generate.py

Geometry contract (shared with the shell's BootHandoff, see image/plymouth/SPEC.md):
  reference canvas 1920x1080, emblem center (960, 480), wing ring radius R=78, stroke W=26.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parents[1] / "files/usr/share/plymouth/themes/faction"
S = 4                      # supersampling
R, W = 78, 26              # ring radius / stroke at 1080p
BOX = 2 * (R + W)          # wing sprite size (square, center = rotation center)
ACCENT_A = (120, 200, 255) # cool cyan
ACCENT_B = (190, 130, 255) # violet


def wing(color) -> Image.Image:
    """One wing: a tapered arc of ~150 degrees, centered on the sprite center, pointing up."""
    size = BOX * S
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = size / 2
    steps = 90
    import math
    for i in range(steps):
        t = i / (steps - 1)
        ang = math.radians(-165 + 150 * t)          # sweep across the top
        w = (W * S) * (0.25 + 0.75 * math.sin(math.pi * t))   # taper both ends
        x = c + R * S * math.cos(ang)
        y = c + R * S * math.sin(ang)
        a = int(255 * (0.55 + 0.45 * math.sin(math.pi * t)))
        d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=color + (a,))
    img = img.resize((BOX, BOX), Image.LANCZOS)
    glow = img.filter(ImageFilter.GaussianBlur(6))
    out = Image.alpha_composite(glow, img)
    return out


def font(px):
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            pass
    return ImageFont.load_default()


def wordmark() -> Image.Image:
    text = "F4CTi0N"
    f = font(64)
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = tmp.textbbox((0, 0), text, font=f)
    f2 = font(30)
    l2, t2, r2, b2 = tmp.textbbox((0, 0), "OS", font=f2)
    w = (r - l) + 18 + (r2 - l2) + 8
    h = (b - t) + 16
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((-l, -t + 4), text, font=f, fill=(245, 248, 255, 255))
    d.text(((r - l) + 18 - l2, (b - t) - (b2 - t2) + 4 - t2), "OS", font=f2, fill=ACCENT_A + (255,))
    return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    wing(ACCENT_A).save(OUT / "wing-a.png")
    wing(ACCENT_B).rotate(180).save(OUT / "wing-b.png")
    wordmark().save(OUT / "wordmark.png")
    # static fallback / shell first frame reference
    bg = Image.new("RGBA", (1920, 1080), (6, 8, 16, 255))
    a, b = Image.open(OUT / "wing-a.png"), Image.open(OUT / "wing-b.png")
    # rest pose: wings side by side (A rotated -90 = left, B +90 = right), pulled in by 10px
    la = a.rotate(90, resample=Image.BICUBIC)
    lb = b.rotate(90, resample=Image.BICUBIC)
    cx, cy = 960, 480
    bg.alpha_composite(la, (cx - BOX // 2 - 10, cy - BOX // 2))
    bg.alpha_composite(lb, (cx - BOX // 2 + 10, cy - BOX // 2))
    wm = wordmark()
    bg.alpha_composite(wm, (cx - wm.width // 2, cy + R + W + 40))
    bg.convert("RGB").save(OUT / "preview-final.png")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
