"""Pre-OCR photo quality gate — prefer RETAKE_PHOTO over silent bad extraction."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from app.core.config import settings


@dataclass
class QualityIssue:
    code: str
    message: str


@dataclass
class QualityReport:
    ok: bool
    issues: list[QualityIssue] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)

    @property
    def warning_strings(self) -> list[str]:
        return [f"{i.code}:{i.message}" for i in self.issues]


def assess_gray(gray: np.ndarray) -> QualityReport:
    """
    Detect blur, low resolution, heavy glare, and likely cropped edges.

    Does not block OCR — callers attach warnings so the worker can re-upload.
    """
    if not settings.ENABLE_PHOTO_QUALITY_GATE:
        return QualityReport(ok=True)

    image = gray
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if image.dtype != np.uint8:
        image = image.astype(np.uint8)

    h, w = image.shape[:2]
    issues: list[QualityIssue] = []
    metrics: dict[str, float] = {"width": float(w), "height": float(h)}

    long_side = max(h, w)
    short_side = min(h, w)
    if long_side < settings.PHOTO_MIN_LONG_SIDE:
        issues.append(
            QualityIssue(
                code="LOW_RES",
                message=(
                    f"Image long side {long_side}px below "
                    f"{settings.PHOTO_MIN_LONG_SIDE}px — retake closer / higher res"
                ),
            )
        )

    # Blur via Laplacian variance (downscale for speed).
    probe = image
    if long_side > 1200:
        scale = 1200.0 / long_side
        probe = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    lap = cv2.Laplacian(probe, cv2.CV_64F)
    blur_var = float(lap.var())
    metrics["laplacian_var"] = blur_var
    if blur_var < settings.PHOTO_BLUR_VARIANCE_MIN:
        issues.append(
            QualityIssue(
                code="BLURRY",
                message=(
                    f"Image appears blurry (sharpness={blur_var:.1f}) — "
                    "hold steady and retake"
                ),
            )
        )

    # Glare: fraction of near-white pixels.
    glare_ratio = float(np.mean(image >= 245))
    metrics["glare_ratio"] = glare_ratio
    if glare_ratio >= settings.PHOTO_GLARE_RATIO_MAX:
        issues.append(
            QualityIssue(
                code="GLARE",
                message=(
                    f"Heavy glare/specular highlights ({glare_ratio:.0%}) — "
                    "retake without flash reflection"
                ),
            )
        )

    # Cropped / cut-off: dark border incomplete on ink-heavy pages is weak;
    # use very low edge ink density on a border band as a soft signal.
    band = max(2, min(h, w) // 40)
    border = np.concatenate(
        [
            image[:band, :].ravel(),
            image[-band:, :].ravel(),
            image[:, :band].ravel(),
            image[:, -band:].ravel(),
        ]
    )
    edge_ink = float(np.mean(border < 40))
    metrics["edge_ink_ratio"] = edge_ink
    # High edge ink can mean content cut at frame edge.
    if edge_ink >= settings.PHOTO_EDGE_INK_MAX and short_side >= 200:
        issues.append(
            QualityIssue(
                code="CROPPED",
                message="Document may be cut off at the edges — retake full document in frame",
            )
        )

    if issues:
        # Aggregate worker-facing code.
        issues.insert(
            0,
            QualityIssue(
                code="RETAKE_PHOTO",
                message="Photo quality is poor — please retake and re-upload",
            ),
        )

    return QualityReport(ok=not issues, issues=issues, metrics=metrics)
