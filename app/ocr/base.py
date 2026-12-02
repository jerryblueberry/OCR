from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.ocr.layout import OCRLine, OCRToken


@dataclass
class OCRResult:
    text: str
    mean_confidence: float | None
    tokens: list[OCRToken] = field(default_factory=list)
    lines: list[OCRLine] = field(default_factory=list)
    preprocess_variant: str = "primary"


class OCREngine(ABC):
    """Vendor-agnostic OCR interface. Extractors depend on this, not Tesseract."""

    @abstractmethod
    def extract_text(self, image_bytes: bytes) -> OCRResult:
        raise NotImplementedError
