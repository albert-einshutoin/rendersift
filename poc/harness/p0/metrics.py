"""Image comparison: pixel diff ratio, SSIM, blank detection, determinism hashes."""
from __future__ import annotations

import hashlib
import pathlib

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity

CHANNEL_TOLERANCE = 25      # a pixel "differs" if any RGB channel moves more than this
BLANK_MODE_SHARE = 0.995    # >= this share of one colour = blank


def load_rgb(path: str | pathlib.Path) -> np.ndarray:
    with Image.open(path) as im:
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im)
        return np.asarray(im.convert("RGB"), dtype=np.uint8)


def _align(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pad both to a common size; returns the padded arrays and a mask of the padding."""
    h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])
    out, pad = [], np.zeros((h, w), dtype=bool)
    for img in (a, b):
        canvas = np.zeros((h, w, 3), dtype=np.uint8)
        canvas[: img.shape[0], : img.shape[1]] = img
        m = np.ones((h, w), dtype=bool)
        m[: img.shape[0], : img.shape[1]] = False
        pad |= m
        out.append(canvas)
    return out[0], out[1], pad


def _shift_tolerant(a: np.ndarray, b: np.ndarray, radius: int) -> np.ndarray:
    """A pixel of `a` matches if some pixel of `b` within `radius` px is within tolerance.

    Supplementary metric only: separates sub-pixel/1px placement and anti-aliasing noise from
    real content or layout differences. The threshold uses the strict per-pixel diff.
    """
    h, w = a.shape[:2]
    p = radius
    bp = np.pad(b.astype(np.int16), ((p, p), (p, p), (0, 0)), mode="edge")
    a16 = a.astype(np.int16)
    matched = np.zeros((h, w), dtype=bool)
    for dy in range(-p, p + 1):
        for dx in range(-p, p + 1):
            window = bp[p + dy: p + dy + h, p + dx: p + dx + w]
            matched |= np.abs(a16 - window).max(axis=2) <= CHANNEL_TOLERANCE
    return ~matched


def compare(a: np.ndarray, b: np.ndarray, shift_tolerant: bool = False) -> dict:
    a2, b2, pad = _align(a, b)
    delta = np.abs(a2.astype(np.int16) - b2.astype(np.int16)).max(axis=2)
    differs = (delta > CHANNEL_TOLERANCE) | pad
    # Symmetric: a pixel differs if either side has nothing close within 1 px.
    loose = (_shift_tolerant(a2, b2, 1) | _shift_tolerant(b2, a2, 1)) | pad if shift_tolerant else None
    exact = (delta == 0) & ~pad
    ga = np.asarray(Image.fromarray(a2).convert("L"), dtype=np.float64)
    gb = np.asarray(Image.fromarray(b2).convert("L"), dtype=np.float64)
    return {
        "diff_ratio": float(differs.mean()),
        "diff_ratio_1px": float(loose.mean()) if loose is not None else None,
        "exact_ratio": float(exact.mean()),
        "ssim": float(structural_similarity(ga, gb, data_range=255)),
        "size_mismatch": a.shape != b.shape,
        "mask": differs,
    }


def diff_image(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> Image.Image:
    """Faded grayscale of `a` with differing pixels in red."""
    a2, _, _ = _align(a, b)
    gray = np.asarray(Image.fromarray(a2).convert("L"), dtype=np.float64)
    base = (255 - (255 - gray) * 0.25).astype(np.uint8)
    rgb = np.stack([base] * 3, axis=2)
    rgb[mask] = (220, 30, 30)
    return Image.fromarray(rgb)


def is_blank(img: np.ndarray) -> bool:
    flat = img.reshape(-1, 3)
    packed = (flat[:, 0].astype(np.uint32) << 16) | (flat[:, 1].astype(np.uint32) << 8) | flat[:, 2]
    _, counts = np.unique(packed, return_counts=True)
    return counts.max() / packed.size >= BLANK_MODE_SHARE


def file_sha(path: str | pathlib.Path) -> str:
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()[:16]


def pixel_sha(img: np.ndarray) -> str:
    return hashlib.sha256(img.tobytes()).hexdigest()[:16]
