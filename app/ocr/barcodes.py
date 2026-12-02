"""QR / barcode decode via OpenCV (no extra dependency)."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class BarcodeHit:
    value: str
    symbology: str  # qr | barcode
    bbox: list[float] | None = None  # normalised 0..1 if points known


def decode_qr_from_gray(gray: np.ndarray) -> list[BarcodeHit]:
    if gray is None or gray.size == 0:
        return []
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    detector = cv2.QRCodeDetector()
    hits: list[BarcodeHit] = []

    # Multi-detect when available.
    if hasattr(detector, "detectAndDecodeMulti"):
        try:
            ok, decoded, points, _ = detector.detectAndDecodeMulti(gray)
            if ok and decoded:
                h, w = gray.shape[:2]
                for i, value in enumerate(decoded):
                    if not value:
                        continue
                    bbox = None
                    if points is not None and i < len(points):
                        bbox = _points_to_bbox(points[i], w, h)
                    hits.append(BarcodeHit(value=value.strip(), symbology="qr", bbox=bbox))
                if hits:
                    return hits
        except Exception:  # noqa: BLE001
            pass

    value, points, _ = detector.detectAndDecode(gray)
    if value:
        h, w = gray.shape[:2]
        bbox = _points_to_bbox(points, w, h) if points is not None else None
        hits.append(BarcodeHit(value=value.strip(), symbology="qr", bbox=bbox))
    return hits


def decode_qr_from_image_bytes(image_bytes: bytes) -> list[BarcodeHit]:
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        return []
    return decode_qr_from_gray(gray)


def _points_to_bbox(points, width: int, height: int) -> list[float] | None:
    try:
        pts = np.array(points).reshape(-1, 2)
        x0, y0 = pts.min(axis=0)
        x1, y1 = pts.max(axis=0)
        w = float(width) or 1.0
        h = float(height) or 1.0
        return [
            round(float(x0) / w, 4),
            round(float(y0) / h, 4),
            round(float(x1) / w, 4),
            round(float(y1) / h, 4),
        ]
    except Exception:  # noqa: BLE001
        return None
