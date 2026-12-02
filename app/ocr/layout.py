"""Layout-aware OCR structures — tokens/lines with geometry (Mindee-style).

Tesseract image_to_data already returns boxes; we reconstruct reading-order
text with newlines so typed extractors get cleaner section/line structure
without rewriting every regex extractor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OCRToken:
    text: str
    confidence: float  # 0..100 from Tesseract, -1 unknown
    left: int
    top: int
    width: int
    height: int
    block_num: int
    par_num: int
    line_num: int
    word_num: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def cx(self) -> float:
        return self.left + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.top + self.height / 2.0


@dataclass(frozen=True, slots=True)
class OCRLine:
    text: str
    tokens: tuple[OCRToken, ...]
    left: int
    top: int
    right: int
    bottom: int
    mean_confidence: float | None


def tokens_from_tesseract_data(data: dict) -> list[OCRToken]:
    """Parse pytesseract image_to_data DICT into typed tokens."""
    n = len(data.get("text", []))
    tokens: list[OCRToken] = []
    for i in range(n):
        raw = (data["text"][i] or "").strip()
        if not raw:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError, KeyError):
            conf = -1.0
        tokens.append(
            OCRToken(
                text=raw,
                confidence=conf,
                left=int(data.get("left", [0])[i] or 0),
                top=int(data.get("top", [0])[i] or 0),
                width=int(data.get("width", [0])[i] or 0),
                height=int(data.get("height", [0])[i] or 0),
                block_num=int(data.get("block_num", [0])[i] or 0),
                par_num=int(data.get("par_num", [0])[i] or 0),
                line_num=int(data.get("line_num", [0])[i] or 0),
                word_num=int(data.get("word_num", [0])[i] or 0),
            )
        )
    return tokens


def tokens_from_rapidocr(detections: list) -> list[OCRToken]:
    """
    Map RapidOCR detections to OCRToken list.

    Each detection is typically ``[box_4x2, text, score]`` where score is 0..1.
    Words on the same detection share a line_num; reading order is top→left.
    """
    if not detections:
        return []

    parsed: list[tuple[float, float, list[OCRToken]]] = []
    for line_idx, item in enumerate(detections):
        try:
            box, text, score = item[0], item[1], item[2]
        except (TypeError, IndexError, ValueError):
            continue
        raw = (text or "").strip()
        if not raw:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        left = int(min(xs))
        top = int(min(ys))
        right = int(max(xs))
        bottom = int(max(ys))
        width = max(1, right - left)
        height = max(1, bottom - top)
        try:
            conf = float(score) * 100.0  # RapidOCR is 0..1; tokens use 0..100
        except (TypeError, ValueError):
            conf = -1.0

        words = raw.split()
        if not words:
            words = [raw]
        word_w = max(1, width // max(len(words), 1))
        line_tokens: list[OCRToken] = []
        for wi, word in enumerate(words):
            line_tokens.append(
                OCRToken(
                    text=word,
                    confidence=conf,
                    left=left + wi * word_w,
                    top=top,
                    width=word_w if wi < len(words) - 1 else max(1, right - (left + wi * word_w)),
                    height=height,
                    block_num=0,
                    par_num=0,
                    line_num=line_idx,
                    word_num=wi + 1,
                )
            )
        cy = top + height / 2.0
        cx = left + width / 2.0
        parsed.append((cy, cx, line_tokens))

    parsed.sort(key=lambda t: (t[0], t[1]))
    # Re-number line_num in reading order.
    tokens: list[OCRToken] = []
    for new_line, (_cy, _cx, line_tokens) in enumerate(parsed):
        for tok in line_tokens:
            tokens.append(
                OCRToken(
                    text=tok.text,
                    confidence=tok.confidence,
                    left=tok.left,
                    top=tok.top,
                    width=tok.width,
                    height=tok.height,
                    block_num=0,
                    par_num=0,
                    line_num=new_line,
                    word_num=tok.word_num,
                )
            )
    return tokens


def group_lines(tokens: list[OCRToken]) -> list[OCRLine]:
    """Group tokens into reading-order lines using Tesseract line indices."""
    if not tokens:
        return []
    buckets: dict[tuple[int, int, int], list[OCRToken]] = {}
    order: list[tuple[int, int, int]] = []
    for tok in tokens:
        key = (tok.block_num, tok.par_num, tok.line_num)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(tok)

    lines: list[OCRLine] = []
    for key in order:
        words = sorted(buckets[key], key=lambda t: (t.left, t.word_num))
        text = " ".join(t.text for t in words).strip()
        if not text:
            continue
        confs = [t.confidence for t in words if t.confidence >= 0]
        mean = sum(confs) / len(confs) if confs else None
        lines.append(
            OCRLine(
                text=text,
                tokens=tuple(words),
                left=min(t.left for t in words),
                top=min(t.top for t in words),
                right=max(t.right for t in words),
                bottom=max(t.bottom for t in words),
                mean_confidence=mean,
            )
        )
    # Stable top-to-bottom, left-to-right sort as a safety net.
    lines.sort(key=lambda ln: (ln.top // 8, ln.left))
    return lines


def structured_text_from_tokens(tokens: list[OCRToken]) -> str:
    """Newline-preserving page text reconstructed from vision layout."""
    return "\n".join(line.text for line in group_lines(tokens)).strip()


def mean_token_confidence(tokens: list[OCRToken]) -> float | None:
    confs = [t.confidence for t in tokens if t.confidence >= 0]
    if not confs:
        return None
    return (sum(confs) / len(confs)) / 100.0


_LABEL_SPLIT = re.compile(r"[:\-–—|]\s*")


def find_value_near_label(
    lines: list[OCRLine],
    labels: list[str],
    *,
    max_dx_ratio: float = 0.55,
    max_dy_ratio: float = 0.035,
) -> list[tuple[str, str, float]]:
    """
    Spatial label→value search over layout lines (right-of / below label).

    Returns list of (value, matched_label, score) sorted best-first.
    Works when OCR keeps label and value on the same or adjacent lines.
    """
    if not lines or not labels:
        return []
    page_h = max((ln.bottom for ln in lines), default=1) or 1
    page_w = max((ln.right for ln in lines), default=1) or 1
    label_norms = [(lab, lab.lower().strip()) for lab in labels if lab.strip()]
    hits: list[tuple[str, str, float]] = []

    for i, line in enumerate(lines):
        lower = line.text.lower()
        for lab, lab_l in label_norms:
            if lab_l not in lower:
                continue
            # Same-line value after label / separator.
            idx = lower.find(lab_l)
            after = line.text[idx + len(lab) :].strip()
            after = _LABEL_SPLIT.split(after, maxsplit=1)[-1].strip() if after else ""
            if after and len(after) >= 2:
                hits.append((after, lab, 0.9))
                continue
            # Value on next line(s) roughly under/right of label.
            for j in range(i + 1, min(i + 3, len(lines))):
                nxt = lines[j]
                dy = abs(nxt.top - line.bottom) / page_h
                dx = abs(nxt.left - line.left) / page_w
                if dy > max_dy_ratio * 4 and dx > max_dx_ratio:
                    continue
                candidate = nxt.text.strip()
                if len(candidate) < 2:
                    continue
                if any(other.lower() in candidate.lower() for _, other in label_norms):
                    continue
                score = 0.8 if dy < max_dy_ratio * 2 else 0.65
                hits.append((candidate, lab, score))
                break

    hits.sort(key=lambda h: h[2], reverse=True)
    return hits
