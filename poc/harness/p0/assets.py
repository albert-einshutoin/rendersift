"""Side-by-side Servo | Chromium | diff images for the report (downscaled JPEG)."""
from __future__ import annotations

import pathlib

import numpy as np
from PIL import Image, ImageDraw

from .metrics import diff_image

PANEL_WIDTH = {True: 420, False: 240}  # desktop vs mobile panel width in px
GAP, LABEL_H = 8, 22


def side_by_side(dest: pathlib.Path, case: str, servo: np.ndarray, chrome: np.ndarray, mask: np.ndarray) -> str:
    dest.mkdir(parents=True, exist_ok=True)
    panels = [Image.fromarray(servo), Image.fromarray(chrome), diff_image(servo, chrome, mask)]
    width = PANEL_WIDTH[servo.shape[1] >= 800]
    scaled = [p.resize((width, round(p.height * width / p.width)), Image.LANCZOS) for p in panels]
    h = max(p.height for p in scaled) + LABEL_H
    sheet = Image.new("RGB", (width * 3 + GAP * 2, h), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (p, label) in enumerate(zip(scaled, ("Servo", "Chromium", "diff (red = |Δ|>25)"))):
        x = i * (width + GAP)
        draw.text((x + 4, 4), label, fill=(30, 30, 30))
        sheet.paste(p, (x, LABEL_H))
    name = case.replace("@", "_") + ".jpg"
    sheet.save(dest / name, quality=80, optimize=True)
    return f"p0-assets/{name}"
