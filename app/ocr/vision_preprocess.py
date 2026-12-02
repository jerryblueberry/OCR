"""OpenCV vision preprocessing for robust, Mindee-style OCR input.

Primary path stays light and fast. Escalation / strong_preprocess run only when
mean OCR confidence is low — keeps latency scalable under load.
"""

from __future__ import annotations

import cv2
import numpy as np

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def ensure_uint8_gray(gray: np.ndarray) -> np.ndarray:
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    if gray.dtype != np.uint8:
        gray = gray.astype(np.uint8)
    return gray


def estimate_skew_degrees(gray: np.ndarray) -> float:
    """Estimate page skew via min-area rect on ink pixels. Returns degrees."""
    h, w = gray.shape[:2]
    if h < 40 or w < 40:
        return 0.0
    # Downscale for speed on high-DPI rasters.
    scale = 1.0
    if max(h, w) > 1600:
        scale = 1600.0 / max(h, w)
        small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    else:
        small = gray
    blur = cv2.GaussianBlur(small, (3, 3), 0)
    edges = cv2.Canny(blur, 50, 150)
    coords = np.column_stack(np.where(edges > 0))
    if coords.shape[0] < 80:
        return 0.0
    # sample for speed
    if coords.shape[0] > 8000:
        idx = np.linspace(0, coords.shape[0] - 1, 8000).astype(np.int32)
        coords = coords[idx]
    rect = cv2.minAreaRect(coords.astype(np.float32))
    angle = float(rect[-1])
    # OpenCV minAreaRect angle is in [-90, 0); normalise to small skew.
    if angle < -45:
        angle += 90
    return angle


def deskew_gray(gray: np.ndarray, angle: float | None = None) -> np.ndarray:
    """Rotate grayscale page to correct small skew. No-op when nearly upright."""
    if not settings.OCR_DESKEW_ENABLED:
        return gray
    if angle is None:
        angle = estimate_skew_degrees(gray)
    if abs(angle) < settings.OCR_DESKEW_MIN_DEGREES:
        return gray
    if abs(angle) > 15.0:
        # Likely mis-estimate — skip rather than wreck the page.
        return gray
    h, w = gray.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
    return cv2.warpAffine(
        gray,
        matrix,
        (w, h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def autocontrast_gray(gray: np.ndarray, low_pct: float = 1.0, high_pct: float = 99.0) -> np.ndarray:
    lo, hi = np.percentile(gray, (low_pct, high_pct))
    if hi <= lo:
        return gray
    scaled = np.clip((gray.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255)
    return scaled.astype(np.uint8)


def limit_long_side(gray: np.ndarray, max_px: int | None = None) -> np.ndarray:
    """Downscale so the long side is at most max_px (keeps OCR CPU-bounded)."""
    max_px = max_px if max_px is not None else settings.OCR_MAX_LONG_SIDE
    if max_px <= 0:
        return gray
    h, w = gray.shape[:2]
    long_side = max(h, w)
    if long_side <= max_px:
        return gray
    scale = max_px / float(long_side)
    return cv2.resize(
        gray,
        None,
        fx=scale,
        fy=scale,
        interpolation=cv2.INTER_AREA,
    )


def correct_orientation_osd(gray: np.ndarray) -> np.ndarray:
    """Rotate 90/180/270 via Tesseract OSD. No-op when disabled or uncertain."""
    if not settings.OCR_OSD_ENABLED:
        return gray
    image = ensure_uint8_gray(gray)
    h, w = image.shape[:2]
    if h < 80 or w < 80:
        return image
    try:
        import pytesseract

        # OSD is expensive on huge rasters — work on a downscaled copy.
        probe = limit_long_side(image, max_px=1200)
        osd = pytesseract.image_to_osd(probe, output_type=pytesseract.Output.DICT)
        rotate = int(osd.get("rotate", 0) or 0)
        conf = float(osd.get("orientation_conf", 0) or 0)
        if rotate not in (90, 180, 270) or conf < 1.5:
            return image
        # OpenCV rotate codes: 90 clockwise = ROTATE_90_CLOCKWISE which is
        # opposite of Tesseract's "rotate" (degrees to make upright).
        if rotate == 90:
            return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
        if rotate == 180:
            return cv2.rotate(image, cv2.ROTATE_180)
        if rotate == 270:
            return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    except Exception as exc:  # noqa: BLE001
        logger.debug("ocr_osd_skipped err=%s", type(exc).__name__)
    return image


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as TL, TR, BR, BL."""
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1).reshape(-1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def warp_document_perspective(gray: np.ndarray) -> np.ndarray:
    """Perspective-correct a document quad when a confident contour is found."""
    if not settings.OCR_PERSPECTIVE_ENABLED:
        return gray
    image = ensure_uint8_gray(gray)
    h, w = image.shape[:2]
    if h < 100 or w < 100:
        return image

    # Work on a downscaled copy for contour detection, then warp original.
    scale = 1.0
    work = image
    if max(h, w) > 1400:
        scale = 1400.0 / max(h, w)
        work = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    blur = cv2.GaussianBlur(work, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return image

    page_area = float(work.shape[0] * work.shape[1])
    best = None
    best_area = 0.0
    for cnt in contours:
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) != 4:
            continue
        area = float(cv2.contourArea(approx))
        # Must cover a substantial fraction of the frame (phone photo of a card/page).
        if area < page_area * 0.35 or area > page_area * 0.98:
            continue
        if area > best_area:
            best_area = area
            best = approx.reshape(4, 2).astype(np.float32)

    if best is None:
        return image

    # Scale quad back to original resolution.
    if scale != 1.0:
        best = best / scale
    ordered = _order_quad_points(best)
    (tl, tr, br, bl) = ordered
    width_a = float(np.linalg.norm(br - bl))
    width_b = float(np.linalg.norm(tr - tl))
    height_a = float(np.linalg.norm(tr - br))
    height_b = float(np.linalg.norm(tl - bl))
    out_w = int(max(width_a, width_b))
    out_h = int(max(height_a, height_b))
    if out_w < 80 or out_h < 80:
        return image
    # Reject near-identity warps (already flat).
    if abs(out_w - w) / max(w, 1) < 0.02 and abs(out_h - h) / max(h, 1) < 0.02:
        return image

    dst = np.array(
        [[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(ordered, dst)
    warped = cv2.warpPerspective(image, matrix, (out_w, out_h), flags=cv2.INTER_LINEAR)
    logger.info("ocr_perspective_warp from=%sx%s to=%sx%s", w, h, out_w, out_h)
    return warped


def reduce_glare(gray: np.ndarray) -> np.ndarray:
    """Soften specular highlights that wash out text on phone photos."""
    image = ensure_uint8_gray(gray)
    # Bright specular spots: clip extreme highs toward local median.
    blur = cv2.medianBlur(image, 21)
    highlight = image > 245
    if not np.any(highlight):
        return image
    out = image.copy()
    out[highlight] = blur[highlight]
    # Mild morphological close on residual hot pixels.
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = ((out > 240).astype(np.uint8)) * 255
    if int(mask.sum()) == 0:
        return out
    inpainted = cv2.inpaint(out, mask, 3, cv2.INPAINT_TELEA)
    return inpainted


def primary_preprocess(gray: np.ndarray) -> np.ndarray:
    """
    Fast primary vision pass used for every OCR page.

    Light denoise + deskew + autocontrast. Avoid full-page CLAHE/threshold —
    those destroy photo ID stock and WWCC artwork.
    """
    image = ensure_uint8_gray(gray)
    image = cv2.medianBlur(image, 3)
    image = deskew_gray(image)
    return autocontrast_gray(image)


def strong_preprocess(gray: np.ndarray) -> np.ndarray:
    """
    Heavier pass before fallback OCR (RapidOCR).

    OSD → perspective warp → primary light cleanup → long-side limit.
    Not used on every request — only when primary confidence is weak.
    """
    image = ensure_uint8_gray(gray)
    image = correct_orientation_osd(image)
    image = warp_document_perspective(image)
    image = primary_preprocess(image)
    if settings.OCR_GLARE_ESCALATE:
        image = reduce_glare(image)
    return limit_long_side(image)


def variant_clahe(gray: np.ndarray) -> np.ndarray:
    base = ensure_uint8_gray(gray)
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(base)


def variant_adaptive(gray: np.ndarray) -> np.ndarray:
    base = ensure_uint8_gray(gray)
    blur = cv2.GaussianBlur(base, (3, 3), 0)
    return cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
    )


def variant_sharpen(gray: np.ndarray) -> np.ndarray:
    base = ensure_uint8_gray(gray)
    blur = cv2.GaussianBlur(base, (0, 0), 1.0)
    return cv2.addWeighted(base, 1.5, blur, -0.5, 0)


def escalation_variants(gray: np.ndarray) -> list[tuple[str, np.ndarray]]:
    """Ordered fallbacks when primary OCR confidence is weak."""
    prepared = primary_preprocess(gray)
    variants: list[tuple[str, np.ndarray]] = [
        ("clahe", variant_clahe(prepared)),
        ("sharpen", variant_sharpen(prepared)),
        ("adaptive", variant_adaptive(prepared)),
    ]
    if settings.OCR_GLARE_ESCALATE:
        variants.insert(0, ("glare", reduce_glare(prepared)))
    return variants
