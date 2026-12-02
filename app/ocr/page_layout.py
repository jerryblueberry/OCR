"""PageLayout — shared spatial primitives for extractors (Mindee-style)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ocr.layout import OCRLine, OCRToken, find_value_near_label


@dataclass
class SpatialHit:
    value: str
    label: str
    score: float
    page_number: int
    # Pixel bbox on the page raster / PDF coordinate space used for lines.
    bbox_px: tuple[float, float, float, float] | None = None
    # Normalised 0..1 relative to estimated/known page size.
    bbox: list[float] | None = None


@dataclass
class PageLayout:
    """Multi-page layout with lines (and optional tokens) for spatial search."""

    page_lines: dict[int, list[OCRLine]] = field(default_factory=dict)
    page_sizes: dict[int, tuple[float, float]] = field(default_factory=dict)

    @classmethod
    def from_pages(
        cls,
        pages: list[tuple[int, list[OCRLine], tuple[float, float] | None]],
    ) -> PageLayout:
        layout = cls()
        for page_number, lines, size in pages:
            if not lines:
                continue
            layout.page_lines[page_number] = list(lines)
            if size is not None:
                layout.page_sizes[page_number] = size
            else:
                layout.page_sizes[page_number] = _estimate_size(lines)
        return layout

    @property
    def lines(self) -> list[OCRLine]:
        out: list[OCRLine] = []
        for page in sorted(self.page_lines):
            out.extend(self.page_lines[page])
        return out

    def lines_for_page(self, page_number: int) -> list[OCRLine]:
        return self.page_lines.get(page_number, [])

    def right_of(self, label: str, *, page_number: int | None = None) -> SpatialHit | None:
        hits = self._label_hits([label], page_number=page_number)
        same_line = [h for h in hits if h.score >= 0.85]
        return same_line[0] if same_line else (hits[0] if hits else None)

    def below(self, label: str, *, page_number: int | None = None) -> SpatialHit | None:
        hits = self._label_hits([label], page_number=page_number)
        below_hits = [h for h in hits if h.score < 0.85]
        return below_hits[0] if below_hits else (hits[0] if hits else None)

    def same_row(self, y: float, *, page_number: int, tol_ratio: float = 0.02) -> list[OCRLine]:
        lines = self.lines_for_page(page_number)
        _, h = self.page_sizes.get(page_number, _estimate_size(lines))
        tol = max(h * tol_ratio, 8.0)
        return [ln for ln in lines if abs(ln.top - y) <= tol or abs(ln.bottom - y) <= tol]

    def key_value_pairs(
        self,
        labels: list[str],
        *,
        page_number: int | None = None,
    ) -> list[SpatialHit]:
        return self._label_hits(labels, page_number=page_number)

    def _label_hits(
        self,
        labels: list[str],
        *,
        page_number: int | None,
    ) -> list[SpatialHit]:
        pages = (
            [page_number]
            if page_number is not None
            else sorted(self.page_lines.keys())
        )
        hits: list[SpatialHit] = []
        for page in pages:
            lines = self.page_lines.get(page, [])
            if not lines:
                continue
            w, h = self.page_sizes.get(page, _estimate_size(lines))
            for value, lab, score in find_value_near_label(lines, labels):
                bbox_px = _value_bbox(lines, value, lab)
                bbox = _normalise_bbox(bbox_px, w, h) if bbox_px else None
                hits.append(
                    SpatialHit(
                        value=value,
                        label=lab,
                        score=score,
                        page_number=page,
                        bbox_px=bbox_px,
                        bbox=bbox,
                    )
                )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits


def _estimate_size(lines: list[OCRLine]) -> tuple[float, float]:
    if not lines:
        return 1.0, 1.0
    return (
        float(max(ln.right for ln in lines) or 1),
        float(max(ln.bottom for ln in lines) or 1),
    )


def _normalise_bbox(
    bbox_px: tuple[float, float, float, float],
    width: float,
    height: float,
) -> list[float]:
    w = width if width > 0 else 1.0
    h = height if height > 0 else 1.0
    x0, y0, x1, y1 = bbox_px
    return [
        round(max(0.0, min(1.0, x0 / w)), 4),
        round(max(0.0, min(1.0, y0 / h)), 4),
        round(max(0.0, min(1.0, x1 / w)), 4),
        round(max(0.0, min(1.0, y1 / h)), 4),
    ]


def _value_bbox(
    lines: list[OCRLine],
    value: str,
    label: str,
) -> tuple[float, float, float, float] | None:
    value_l = value.lower().strip()
    label_l = label.lower().strip()
    for line in lines:
        if value_l and value_l in line.text.lower():
            # Prefer the span after the label on the same line when present.
            if label_l in line.text.lower() and line.tokens:
                after = _tokens_after_label(line, label_l)
                if after:
                    return (
                        float(min(t.left for t in after)),
                        float(min(t.top for t in after)),
                        float(max(t.right for t in after)),
                        float(max(t.bottom for t in after)),
                    )
            return (float(line.left), float(line.top), float(line.right), float(line.bottom))
    return None


def _tokens_after_label(line: OCRLine, label_l: str) -> list[OCRToken]:
    joined = ""
    cut_index = 0
    for i, tok in enumerate(line.tokens):
        joined = (joined + " " + tok.text).strip().lower()
        if label_l in joined or joined.endswith(label_l.rstrip(":")):
            cut_index = i + 1
            break
    return list(line.tokens[cut_index:]) if cut_index < len(line.tokens) else []


def lines_from_pdf_dict(blocks: list[dict], page_width: float, page_height: float) -> list[OCRLine]:
    """Build OCRLine list from PyMuPDF get_text('dict') blocks (type 0 text)."""
    lines: list[OCRLine] = []
    block_num = 0
    for block in blocks:
        if block.get("type", 0) != 0:
            continue
        line_num = 0
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            parts = [(span.get("text") or "") for span in spans]
            text = "".join(parts).strip()
            if not text:
                continue
            bbox = line.get("bbox") or [0, 0, 0, 0]
            x0, y0, x1, y1 = (float(bbox[i]) if i < len(bbox) else 0.0 for i in range(4))
            tokens: list[OCRToken] = []
            for word_num, span in enumerate(spans):
                st = (span.get("text") or "").strip()
                if not st:
                    continue
                sb = span.get("bbox") or bbox
                sx0, sy0, sx1, sy1 = (
                    float(sb[i]) if i < len(sb) else 0.0 for i in range(4)
                )
                tokens.append(
                    OCRToken(
                        text=st,
                        confidence=100.0,
                        left=int(sx0),
                        top=int(sy0),
                        width=max(1, int(sx1 - sx0)),
                        height=max(1, int(sy1 - sy0)),
                        block_num=block_num,
                        par_num=0,
                        line_num=line_num,
                        word_num=word_num,
                    )
                )
            lines.append(
                OCRLine(
                    text=text,
                    tokens=tuple(tokens),
                    left=int(x0),
                    top=int(y0),
                    right=int(x1),
                    bottom=int(y1),
                    mean_confidence=100.0,
                )
            )
            line_num += 1
        block_num += 1
    # Silence unused in public API — kept for callers that want scale later.
    _ = (page_width, page_height)
    return lines


_KV_LINE = re.compile(
    r"(?i)^\s*([A-Za-z][A-Za-z0-9 /&\-]{1,40}?)\s*[:\-–—|]\s*(.+?)\s*$"
)


def naive_key_value_from_text_lines(text: str) -> list[tuple[str, str]]:
    """Fallback KV pairs when no geometry is available."""
    pairs: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = _KV_LINE.match(line)
        if match:
            pairs.append((match.group(1).strip(), match.group(2).strip()))
    return pairs
