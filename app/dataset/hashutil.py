"""Content and perceptual hashing without logging file contents."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
from PIL import Image


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def average_phash(image: Image.Image | np.ndarray, *, hash_size: int = 8) -> str:
    """Simple average hash (aHash) hex string for near-duplicate detection."""
    if isinstance(image, np.ndarray):
        if image.ndim == 2:
            pil = Image.fromarray(image)
        else:
            pil = Image.fromarray(image[:, :, ::-1] if image.shape[2] == 3 else image)
    else:
        pil = image
    gray = pil.convert("L").resize((hash_size, hash_size), Image.Resampling.LANCZOS)
    pixels = np.asarray(gray, dtype=np.float64)
    mean = float(pixels.mean())
    bits = (pixels > mean).astype(np.uint8).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    width = (hash_size * hash_size + 3) // 4
    return f"{value:0{width}x}"


def phash_distance(a: str, b: str) -> int:
    """Hamming distance between two hex aHash strings."""
    if not a or not b:
        return 64
    ia = int(a, 16)
    ib = int(b, 16)
    return int((ia ^ ib).bit_count())
