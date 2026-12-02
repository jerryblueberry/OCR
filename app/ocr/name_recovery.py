"""Secondary OCR pass to recover name tokens lost on dark card backgrounds."""

from __future__ import annotations

import re

import cv2
import numpy as np
import pytesseract

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_NAME_STOPWORDS = {
    "DATE",
    "OF",
    "BIRTH",
    "DOB",
    "NOTICE",
    "NUMBER",
    "EXPIRY",
    "WESTERN",
    "AUSTRALIA",
    "SIGNATURE",
}


def recover_name_line(page_png: bytes, primary_text: str) -> str | None:
    """
    Re-OCR the name value line (to the right of NAME, above DOB).
    Recovers surnames printed on dark WWCC artwork that full-page OCR misses.
    """
    primary_name = _extract_primary_name(primary_text)
    arr = np.frombuffer(page_png, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None

    data = pytesseract.image_to_data(
        image,
        lang=settings.OCR_LANGUAGE,
        config="--psm 6",
        output_type=pytesseract.Output.DICT,
    )

    name_boxes: list[tuple[int, int, int, int]] = []
    for i, raw in enumerate(data.get("text", [])):
        token = (raw or "").strip().upper()
        if token != "NAME":
            continue
        name_boxes.append(
            (
                data["left"][i],
                data["top"][i],
                data["left"][i] + data["width"][i],
                data["top"][i] + data["height"][i],
            )
        )

    h, w = image.shape[:2]
    if not name_boxes:
        logger.info("name_recovery_skip reason=no_name_label")
        return None

    label = min(name_boxes, key=lambda b: b[1])
    label_h = max(label[3] - label[1], 20)
    x1 = max(0, label[2] - 10)
    x2 = w - int(w * 0.02)

    # Try a tight row and a slightly deeper row (dark surname glyphs sit lower).
    crop_specs = (
        (0.50, 0.80),
        (0.50, 1.25),
        (0.35, 1.40),
    )

    best: str | None = None
    for top_pad, bottom_pad in crop_specs:
        y1 = max(0, label[1] - int(label_h * top_pad))
        y2 = min(h, label[3] + int(label_h * bottom_pad))
        if y2 <= y1 + 15 or x2 <= x1 + 40:
            continue
        compact = _ocr_name_band(image[y1:y2, x1:x2])
        if not compact:
            continue
        recovered = _space_compact_name(compact, primary_name)
        if recovered and (
            best is None
            or len(recovered.split()) > len(best.split())
            or len(recovered) > len(best)
        ):
            best = recovered

    if not best:
        logger.info("name_recovery_skip reason=no_improvement")
        return None

    logger.info(
        "name_recovery_ok primary_tokens=%s recovered_tokens=%s",
        len((primary_name or "").split()),
        len(best.split()),
    )
    return best


def merge_name_into_text(page_text: str, recovered_name: str) -> str:
    """Replace the NAME ... value with the recovered full name."""
    pattern = re.compile(r"(NAME\s*[:\-|]?\s*)(.+?)(?=\s+(?:DATE\s+OF\s+BIRTH|DOB|NOTICE|EXPIRY)\b|\s+\||$)", re.IGNORECASE)
    if pattern.search(page_text):
        return pattern.sub(rf"\1{recovered_name} ", page_text, count=1)
    return f"NAME {recovered_name} {page_text}"


def _ocr_name_band(band: np.ndarray) -> str:
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(band)
    scaled = cv2.resize(clahe, None, fx=1.8, fy=1.8, interpolation=cv2.INTER_CUBIC)
    compact = _ocr_letters(scaled)
    right = _ocr_letters(scaled[:, int(scaled.shape[1] * 0.70) :])
    if right and right not in compact:
        compact = f"{compact}{right}"
    compact = re.sub(r"(?:EE|SRS|G|S)+$", "", compact)
    return compact


def _ocr_letters(image: np.ndarray) -> str:
    text = pytesseract.image_to_string(
        image,
        lang=settings.OCR_LANGUAGE,
        config="--oem 3 --psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    )
    return re.sub(r"[^A-Z]", "", text.upper())


def _extract_primary_name(text: str) -> str | None:
    match = re.search(
        r"NAME\s*[:\-|]?\s*([A-Z][A-Z'\-]+(?:\s+[A-Z][A-Z'\-]+){0,5})",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    parts: list[str] = []
    for part in re.sub(r"\s+", " ", match.group(1)).strip(" -").upper().split():
        if part in _NAME_STOPWORDS:
            break
        parts.append(part)
    return " ".join(parts) or None


def _space_compact_name(compact: str, primary_name: str | None) -> str | None:
    compact = compact.upper()
    compact = re.sub(r"(?:EE|SRS|G|S)+$", "", compact)

    tokens: list[str] = []
    rest = compact
    if primary_name:
        for token in primary_name.split():
            token = re.sub(r"[^A-Z]", "", token.upper())
            if not token:
                continue
            if rest.startswith(token):
                tokens.append(token)
                rest = rest[len(token) :]
                continue
            window = rest[: len(token)]
            if window and _hamming(window, token) <= 1:
                tokens.append(token)
                rest = rest[len(token) :]
            else:
                break

    if rest and rest.isalpha() and 2 <= len(rest) <= 20:
        rest = re.sub(r"[GSE]+$", "", rest)
        # Dark-background slips: KALULR/KALUL -> KALUI
        rest = re.sub(r"ULR?$", "UI", rest)
        if 2 <= len(rest) <= 20:
            tokens.append(rest)

    if len(tokens) < 2:
        return None

    spaced = " ".join(tokens)
    if primary_name and len(spaced.replace(" ", "")) <= len(
        primary_name.replace(" ", "")
    ):
        if spaced.replace(" ", "") == primary_name.replace(" ", ""):
            return primary_name.title()
        return None
    return spaced.title()


def _hamming(a: str, b: str) -> int:
    if len(a) != len(b):
        return 99
    return sum(ch1 != ch2 for ch1, ch2 in zip(a, b, strict=True))
