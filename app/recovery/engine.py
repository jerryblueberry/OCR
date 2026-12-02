"""Registry-driven field recovery (type-agnostic OCR ops)."""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from app.core.config import settings
from app.core.logging import get_logger
from app.ocr.region import ocr_region, ocr_region_tokens
from app.ocr.render import page_clip_rect, render_pdf_page_gray
from app.registry.loader import DocumentTypeSpec, load_registry

logger = get_logger(__name__)

_DOB_RE = re.compile(r"\b([0-3]?\d)[./]([0-1]?\d)[./](19\d{2}|20[0-2]\d)\b")
_BLOOD_TOKEN_RE = re.compile(r"^(AB|A|B|O)([+\-])$", re.I)


def text_matches_recovery_triggers(text: str) -> bool:
    lower = text.lower()
    for spec in load_registry().values():
        recovery = spec.recovery
        if not recovery:
            continue
        triggers = [t.lower() for t in recovery.triggers]
        if any(t in lower for t in triggers):
            return True
    return False


def _matching_specs(text: str) -> list[DocumentTypeSpec]:
    lower = text.lower()
    matched: list[DocumentTypeSpec] = []
    for spec in load_registry().values():
        if not spec.recovery:
            continue
        triggers = [t.lower() for t in spec.recovery.triggers]
        if any(t in lower for t in triggers):
            matched.append(spec)
    return matched


def speculative_band_ocr(pdf_path: Path, page_index: int) -> dict[str, str]:
    """
    Run configured mid-band recovery OCR for any registry type that defines a band.

    Safe to overlap with primary page OCR. Call finalize_band_fields() afterward
    with primary text to filter DOB collisions.
    """
    started = time.perf_counter()
    budget = settings.RECOVERY_BUDGET_SEC
    recovered: dict[str, str] = {}

    # Speculative: use every type that declares a recovery band (usually one).
    specs = [s for s in load_registry().values() if s.recovery and s.recovery.band]
    if not specs:
        return {}

    for spec in specs:
        if (time.perf_counter() - started) > budget:
            logger.info("recovery_budget_exhausted stage=speculative")
            break
        band_cfg = spec.recovery.band
        assert band_cfg is not None
        band = _render_band(pdf_path, page_index, band_cfg.box, band_cfg.dpi)
        if band is None:
            continue
        fields = _ocr_band_fields(band, spec, started)
        recovered.update(fields)

    return recovered


def finalize_band_fields(
    band_fields: dict[str, str],
    primary_text: str,
) -> dict[str, str]:
    if not band_fields:
        return {}
    if not text_matches_recovery_triggers(primary_text):
        return {}

    recovered = dict(band_fields)
    dob = recovered.get("date_of_birth")
    if dob:
        issue_expiry = {
            m.group(0)
            for m in re.finditer(
                r"\b([0-9]{1,2}\.[0-9]{1,2}\.[0-9]{2,4})\b", primary_text
            )
        }
        if dob in issue_expiry:
            recovered.pop("date_of_birth", None)

    if recovered:
        logger.info(
            "recovery_ok source=registry_band fields=%s",
            ",".join(sorted(recovered.keys())),
        )
    return recovered


def merge_recovered_into_text(page_text: str, recovered: dict[str, str]) -> str:
    if not recovered:
        return page_text
    parts = [page_text.rstrip()]
    labels = {
        "date_of_birth": "DATE OF BIRTH",
        "gender": "SEX",
        "blood_group": "BLOOD GROUP",
        "document_number": "LICENCE NUMBER",
        "national_id_number": "NATIONAL ID",
    }
    for key, value in recovered.items():
        label = labels.get(key, key.replace("_", " ").upper())
        parts.append(f"{label} {value}")
    return " ".join(parts)


def _render_band(
    pdf_path: Path,
    page_index: int,
    box: list[float],
    dpi: int,
) -> np.ndarray | None:
    try:
        clip = page_clip_rect(pdf_path, page_index, *box)
        return render_pdf_page_gray(pdf_path, page_index, dpi=dpi, clip=clip)
    except Exception:  # noqa: BLE001
        logger.info("recovery_band_render_failed")
        return None


def _ocr_band_fields(
    band: np.ndarray,
    spec: DocumentTypeSpec,
    started: float,
) -> dict[str, str]:
    recovery = spec.recovery
    assert recovery is not None
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(band)
    recovered: dict[str, str] = {}

    # Parallel: sparse token pass + DOB digit crop when configured.
    dob_box = None
    for field_name, field_rec in recovery.fields.items():
        for strat in field_rec.strategies:
            if strat.name == "digit_crop" and field_name == "date_of_birth":
                dob_box = strat.relative_box
                break

    def _tokens():
        # Band is already CLAHE'd — do not preprocess again.
        return ocr_region_tokens(clahe, psm=11, preprocess=None)

    def _dob():
        if not dob_box:
            return ""
        return ocr_region(
            clahe,
            box=dob_box,
            psm=7,
            whitelist="0123456789./",
            preprocess=None,
            oem=3,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        tok_fut = pool.submit(_tokens)
        dob_fut = pool.submit(_dob)
        tokens = tok_fut.result()
        dob_text = dob_fut.result()

    if (time.perf_counter() - started) > settings.RECOVERY_BUDGET_SEC:
        return recovered

    upper_tokens = [(t.upper(), c) for t, c in tokens]

    for field_name, field_rec in recovery.fields.items():
        if field_name in recovered:
            continue
        attempts = 0
        for strat in field_rec.strategies:
            if attempts >= settings.RECOVERY_MAX_ATTEMPTS_PER_FIELD:
                break
            attempts += 1
            value = _apply_strategy(field_name, strat, upper_tokens, dob_text)
            if value:
                recovered[field_name] = value
                logger.info(
                    "recovery_field field=%s strategy=%s",
                    field_name,
                    strat.name,
                )
                break

    return recovered


def _apply_strategy(
    field_name: str,
    strat,
    tokens: list[tuple[str, float]],
    dob_text: str,
) -> str | None:
    if strat.name == "digit_crop" and field_name == "date_of_birth":
        return _parse_dob(dob_text)

    if strat.name == "token_match":
        pattern = re.compile(strat.pattern) if strat.pattern else None
        contains = [c.upper() for c in (strat.contains or [])]
        for token, conf in tokens:
            cleaned = re.sub(r"[^A-Z0-9+\-]", "", token)
            if pattern and conf >= 40 and pattern.fullmatch(cleaned):
                if field_name == "blood_group":
                    m = _BLOOD_TOKEN_RE.fullmatch(cleaned)
                    if m:
                        return f"{m.group(1).upper()}{m.group(2)}"
                return cleaned
            if contains and conf >= 30:
                for needle in contains:
                    if needle in token or needle in cleaned:
                        if needle.startswith("FEM"):
                            return "FEMALE"
                        if needle == "MALE" and "FEM" not in token:
                            return "MALE"
                        return needle
    return None


def _parse_dob(text: str) -> str | None:
    match = _DOB_RE.search(text or "")
    if match:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if 1940 <= year < 2015 and 1 <= day <= 31 and 1 <= month <= 12:
            return f"{day:02d}.{month:02d}.{year:04d}"
    m = re.search(r"([0-3]?\d)[./]([0-1]?\d)[./](0{2,3}[38]|20[0-1]\d)", text or "")
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
        if year.startswith("0"):
            year = "2003"
        year_i = int(year)
        if 1940 <= year_i < 2015 and 1 <= day <= 31 and 1 <= month <= 12:
            return f"{day:02d}.{month:02d}.{year_i:04d}"
    return None
