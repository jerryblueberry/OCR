"""Fast PDF raster helpers — numpy arrays, avoid PNG round-trips."""

from __future__ import annotations

from pathlib import Path

import cv2
import fitz
import numpy as np

from app.core.config import settings


def render_pdf_page_bgr(
    path: Path,
    page_index: int,
    dpi: int | None = None,
    clip: fitz.Rect | None = None,
) -> np.ndarray:
    """Render a PDF page/clip to BGR uint8 (OpenCV)."""
    dpi = dpi or settings.OCR_DPI
    document = fitz.open(path)
    try:
        page = document.load_page(page_index)
        zoom = dpi / 72.0
        pix = page.get_pixmap(
            matrix=fitz.Matrix(zoom, zoom),
            alpha=False,
            clip=clip,
        )
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)
        if pix.n == 4:
            return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
        if pix.n == 3:
            return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    finally:
        document.close()


def render_pdf_page_gray(
    path: Path,
    page_index: int,
    dpi: int | None = None,
    clip: fitz.Rect | None = None,
) -> np.ndarray:
    """
    Render to grayscale via colour pixmap.

    Important: PyMuPDF csGRAY loses Kenyan DOB glyphs; colour→gray keeps them.
    """
    bgr = render_pdf_page_bgr(path, page_index, dpi=dpi, clip=clip)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)


def gray_to_png_bytes(gray: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", gray)
    if not ok:
        raise ValueError("Failed to encode grayscale PNG")
    return encoded.tobytes()


def page_clip_rect(
    path: Path,
    page_index: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> fitz.Rect:
    document = fitz.open(path)
    try:
        rect = document.load_page(page_index).rect
    finally:
        document.close()
    return fitz.Rect(
        rect.x0 + rect.width * x0,
        rect.y0 + rect.height * y0,
        rect.x0 + rect.width * x1,
        rect.y0 + rect.height * y1,
    )
