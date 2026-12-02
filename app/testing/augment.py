"""Seeded image / text augmentations for scenario matrix (D6)."""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import yaml
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


DEFAULT_MATRIX = Path(__file__).resolve().parents[2] / "tests" / "scenarios" / "matrix.yaml"


def load_matrix(path: Path | None = None) -> dict[str, Any]:
    target = path or DEFAULT_MATRIX
    if not target.is_file():
        return {"scenarios": []}
    return yaml.safe_load(target.read_text(encoding="utf-8")) or {"scenarios": []}


def apply_recipe(
    image: Image.Image,
    recipe: dict[str, Any],
    *,
    seed: int = 0,
) -> Image.Image:
    """Apply a deterministic augmentation recipe to an RGB image."""
    rng = random.Random(seed)
    out = image.convert("RGB")
    skew = float(recipe.get("skew_degrees") or 0.0)
    if skew:
        # Slight deterministic jitter around configured skew.
        angle = skew + (rng.random() - 0.5) * 0.2
        out = out.rotate(angle, expand=True, fillcolor=(255, 255, 255))
    blur = float(recipe.get("blur_radius") or 0.0)
    if blur > 0:
        out = out.filter(ImageFilter.GaussianBlur(radius=blur))
    glare = float(recipe.get("glare") or 0.0)
    if glare > 0:
        out = _add_glare(out, intensity=glare, rng=rng)
    jpeg_q = recipe.get("jpeg_quality")
    if jpeg_q is not None:
        from io import BytesIO

        buf = BytesIO()
        out.save(buf, format="JPEG", quality=int(jpeg_q))
        buf.seek(0)
        out = Image.open(buf).convert("RGB")
    contrast = float(recipe.get("contrast") or 1.0)
    if abs(contrast - 1.0) > 1e-6:
        out = ImageEnhance.Contrast(out).enhance(contrast)
    brightness = float(recipe.get("brightness") or 1.0)
    if abs(brightness - 1.0) > 1e-6:
        out = ImageEnhance.Brightness(out).enhance(brightness)
    if recipe.get("grayscale"):
        out = ImageOps.grayscale(out).convert("RGB")
    noise = float(recipe.get("noise") or 0.0)
    if noise > 0:
        out = _add_noise(out, amount=noise, rng=rng)
    return out


def expected_status_for_recipe(recipe: dict[str, Any]) -> str:
    """Soft expectation used by scenario tests / docs (not a hard gate)."""
    return str(recipe.get("expect_status") or "completed")


def _add_glare(image: Image.Image, *, intensity: float, rng: random.Random) -> Image.Image:
    w, h = image.size
    overlay = Image.new("RGB", (w, h), (255, 255, 255))
    cx = int(w * (0.3 + 0.4 * rng.random()))
    cy = int(h * (0.2 + 0.3 * rng.random()))
    radius = int(min(w, h) * (0.15 + 0.2 * intensity))
    pixels = overlay.load()
    for y in range(max(0, cy - radius), min(h, cy + radius)):
        for x in range(max(0, cx - radius), min(w, cx + radius)):
            dist = math.hypot(x - cx, y - cy)
            if dist <= radius:
                fade = 1.0 - (dist / radius)
                pixels[x, y] = (255, 255, 255)
                # blend later
                _ = fade
    return Image.blend(image, overlay, alpha=min(0.55, 0.15 + intensity * 0.4))


def _add_noise(image: Image.Image, *, amount: float, rng: random.Random) -> Image.Image:
    pixels = image.load()
    w, h = image.size
    amp = int(40 * amount)
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = pixels[x, y]
            d = rng.randint(-amp, amp)
            pixels[x, y] = (
                max(0, min(255, r + d)),
                max(0, min(255, g + d)),
                max(0, min(255, b + d)),
            )
    return image
