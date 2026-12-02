from dataclasses import dataclass
from typing import Literal

from app.ocr.layout import OCRLine


@dataclass
class PageText:
    page_number: int
    text: str
    source: Literal["pdf_text", "ocr"]
    mean_ocr_confidence: float | None = None
    lines: list[OCRLine] | None = None
    page_width: float | None = None
    page_height: float | None = None
    barcodes: list[dict] | None = None
    quality_warnings: list[str] | None = None

    def to_dict(self) -> dict:
        payload: dict = {
            "page_number": self.page_number,
            "text": self.text,
            "source": self.source,
            "mean_ocr_confidence": self.mean_ocr_confidence,
            "page_width": self.page_width,
            "page_height": self.page_height,
            "barcodes": self.barcodes,
            "quality_warnings": self.quality_warnings,
        }
        if self.lines:
            payload["lines"] = [
                {
                    "text": ln.text,
                    "left": ln.left,
                    "top": ln.top,
                    "right": ln.right,
                    "bottom": ln.bottom,
                    "mean_confidence": ln.mean_confidence,
                }
                for ln in self.lines
            ]
        else:
            payload["lines"] = None
        return payload


@dataclass
class InspectResult:
    media_type: str  # pdf | jpeg | png | webp | heic | unknown
    page_count: int
    has_text_layer: bool
    extension: str


@dataclass
class PipelineResult:
    pages: list[PageText]
    media_type: str
    page_count: int
    text_source: Literal["pdf_text", "ocr", "mixed", "none"]
    warnings: list[str]
    timings_ms: dict[str, float]
    file_sha256: str | None = None
