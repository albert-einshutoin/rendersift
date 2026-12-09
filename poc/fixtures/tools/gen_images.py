"""Generate the deterministic raster images used by the static fixtures.

Run once; outputs are committed under poc/fixtures/img/. No network.
"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, features

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)


def landscape(w: int, h: int, hue_shift: int) -> Image.Image:
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / h
        sky = (int(250 - 90 * t), int(200 - 60 * t + hue_shift % 40), int(160 + 70 * t))
        for x in range(w):
            ridge = h * (0.55 + 0.12 * math.sin(x / w * 6.3 + hue_shift) + 0.05 * math.sin(x / 23.0))
            if y > ridge:
                d = (y - ridge) / h
                px[x, y] = (int(40 + 60 * d), int(70 + 90 * d + hue_shift % 30), int(60 + 30 * d))
            else:
                px[x, y] = sky
    draw = ImageDraw.Draw(img)
    r = h // 9
    cx, cy = int(w * (0.2 + (hue_shift % 5) * 0.12)), int(h * 0.28)
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 236, 190))
    return img


hero = landscape(1600, 700, 3)
hero.save(OUT / "hero.jpg", quality=82, optimize=True)
for i in range(6):
    tile = landscape(480, 360, i * 7)
    fmt = "webp" if i % 2 else "jpg"
    tile.save(OUT / f"tile-{i}.{fmt}", quality=80)
avatar = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
d = ImageDraw.Draw(avatar)
d.ellipse((0, 0, 127, 127), fill=(180, 68, 31, 255))
d.ellipse((40, 24, 88, 72), fill=(251, 248, 241, 255))
d.ellipse((20, 78, 108, 150), fill=(251, 248, 241, 255))
avatar.save(OUT / "avatar.png", optimize=True)
if features.check("avif"):
    landscape(480, 360, 11).save(OUT / "tile-avif.avif", quality=60)
print("avif:", features.check("avif"))
