"""Type-agnostic region OCR helpers used by the recovery framework."""

from __future__ import annotations

from typing import Iterable

import cv2
import numpy as np
import pytesseract

from app.core.config import settings


def apply_preprocess(gray: np.ndarray, steps: Iterable[str] | None = None) -> np.ndarray:
    image = gray
    for step in steps or ():
        name = step.lower().strip()
        if name == "clahe":
            image = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(image)
        elif name in {"upscale2x", "upscale_2x"}:
            image = cv2.resize(image, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        elif name == "invert":
            image = cv2.bitwise_not(image)
        elif name in {"adaptive_threshold", "adaptive"}:
            image = cv2.adaptiveThreshold(
                image, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
            )
        elif name == "normalize":
            image = cv2.normalize(image, None, 0, 255, cv2.NORM_MINMAX)
    return image


def crop_relative(gray: np.ndarray, box: list[float] | tuple[float, ...]) -> np.ndarray:
    """Crop using relative coords [x0, y0, x1, y1] in 0..1."""
    if gray.ndim != 2 or len(box) != 4:
        return gray
    h, w = gray.shape[:2]
    x0, y0, x1, y1 = box
    return gray[int(h * y0) : int(h * y1), int(w * x0) : int(w * x1)]


def ocr_region(
    gray: np.ndarray,
    *,
    box: list[float] | None = None,
    psm: int = 6,
    whitelist: str | None = None,
    preprocess: list[str] | None = None,
    oem: int = 1,
) -> str:
    """
    OCR a grayscale image (optionally a relative crop).

    The OCR layer stays document-type agnostic — callers supply geometry and
    Tesseract knobs from the registry.
    """
    if gray is None or gray.size == 0:
        return ""
    region = crop_relative(gray, box) if box else gray
    if region.size == 0:
        return ""
    prepared = apply_preprocess(region, preprocess)
    config = f"--oem {oem} --psm {psm}"
    if whitelist:
        config += f" -c tessedit_char_whitelist={whitelist}"
    return pytesseract.image_to_string(
        prepared,
        lang=settings.OCR_LANGUAGE,
        config=config,
    )


def ocr_region_tokens(
    gray: np.ndarray,
    *,
    box: list[float] | None = None,
    psm: int = 11,
    preprocess: list[str] | None = None,
    oem: int = 1,
) -> list[tuple[str, float]]:
    """Return (token, confidence) pairs from image_to_data."""
    if gray is None or gray.size == 0:
        return []
    region = crop_relative(gray, box) if box else gray
    if region.size == 0:
        return []
    prepared = apply_preprocess(region, preprocess)
    data = pytesseract.image_to_data(
        prepared,
        lang=settings.OCR_LANGUAGE,
        config=f"--oem {oem} --psm {psm}",
        output_type=pytesseract.Output.DICT,
    )
    out: list[tuple[str, float]] = []
    for raw, conf in zip(data.get("text", []), data.get("conf", []), strict=False):
        token = (raw or "").strip()
        if not token:
            continue
        try:
            conf_val = float(conf)
        except (TypeError, ValueError):
            conf_val = -1.0
        out.append((token, conf_val))
    return out
