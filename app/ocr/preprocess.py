"""Image preprocessing variants for OCR."""

from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.ocr.vision_preprocess import primary_preprocess


def preprocess_for_ocr(image_bytes: bytes) -> bytes:
    """
    Primary OCR pass (byte path for images).

    Decodes to grayscale, runs the shared OpenCV vision primary pipeline,
    then re-encodes PNG for callers that still use the byte API.
    """
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        image = Image.open(io.BytesIO(image_bytes))
        image = ImageOps.exif_transpose(image)
        gray = np.array(image.convert("L"))
    prepared = primary_preprocess(gray)
    ok, encoded = cv2.imencode(".png", prepared)
    if not ok:
        raise ValueError("Failed to encode preprocessed image")
    return encoded.tobytes()


def preprocess_gray_array(gray: np.ndarray) -> np.ndarray:
    """Fast in-memory primary preprocess for PDF rasters (no PNG encode)."""
    return primary_preprocess(gray)


def preprocess_name_line(image_bytes: bytes) -> bytes:
    """CLAHE for narrow name-line crops where surnames sit on dark artwork."""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        pil = Image.open(io.BytesIO(image_bytes)).convert("L")
        gray = np.array(pil)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(gray)
    ok, encoded = cv2.imencode(".png", clahe)
    if not ok:
        raise ValueError("Failed to encode name-line image")
    return encoded.tobytes()
