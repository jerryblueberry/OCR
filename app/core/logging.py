import hashlib
import logging
from typing import Any
from urllib.parse import urlparse

from app.core.config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

# httpx/httpcore log full request URLs at INFO — redact by raising their level.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """App logger. Never log OCR page text or full file URLs by default."""
    return logging.getLogger(name)


def safe_url_ref(file_url: str) -> str:
    """Host + short hash for logs (never the full URL)."""
    parsed = urlparse(file_url)
    host = (parsed.hostname or "unknown").lower()
    digest = hashlib.sha256(file_url.encode("utf-8")).hexdigest()[:10]
    return f"host={host} url_hash={digest}"


def field_counts(fields: dict) -> dict[str, int]:
    """Counts only — never values."""
    found = missing = low = 0
    for field in fields.values():
        value = getattr(field, "value", None)
        if value is None or value == "":
            missing += 1
            continue
        found += 1
        conf = getattr(field, "confidence", None)
        if conf is not None and conf < 0.75:
            low += 1
    return {"found": found, "missing": missing, "low_confidence": low}


def _fmt_value(value: Any, *, max_len: int = 80) -> str:
    if value is None:
        return "-"
    if isinstance(value, list):
        text = ",".join(str(v) for v in value)
    else:
        text = str(value)
    text = " ".join(text.split())
    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


def log_extraction_audit(
    logger: logging.Logger,
    *,
    document_id: str,
    document_type: str,
    status: str,
    text_source: str | None,
    fields: dict,
    warnings: list | None = None,
    classification_confidence: float | None = None,
    matched_variant: str | None = None,
    compliance_overall: str | None = None,
    timings_ms: dict[str, float] | None = None,
    host_field_mode: bool = False,
) -> None:
    """
    End-of-job audit.

    With ``LOG_LEAN=true`` (default), per-field lines are skipped — use the
    request banner in ``app.core.request_log`` instead. Set ``LOG_VERBOSE=true``
    to restore detailed field lines. Values only when ``LOG_FIELD_VALUES=true``.
    """
    if not settings.LOG_EXTRACTION_AUDIT:
        return

    # Lean mode: RequestTrace banner already covers the summary.
    if settings.LOG_LEAN and not settings.LOG_VERBOSE:
        return

    counts = field_counts(fields)
    warning_codes = sorted(
        {getattr(w, "code", str(w)) for w in (warnings or []) if w}
    )
    timing_bits = ""
    if timings_ms:
        timing_bits = " " + " ".join(
            f"{k}_ms={v:.0f}" for k, v in sorted(timings_ms.items())
        )

    logger.info(
        "extraction_audit document_id=%s type=%s status=%s text_source=%s "
        "class_conf=%s variant=%s host_mode=%s found=%s missing=%s low_conf=%s "
        "compliance=%s warnings=%s%s",
        document_id,
        document_type,
        status,
        text_source or "-",
        f"{classification_confidence:.3f}"
        if classification_confidence is not None
        else "-",
        matched_variant or "-",
        host_field_mode,
        counts["found"],
        counts["missing"],
        counts["low_confidence"],
        compliance_overall or "-",
        ",".join(warning_codes) or "-",
        timing_bits,
    )

    for key in sorted(fields.keys()):
        field = fields[key]
        value = getattr(field, "value", None)
        present = value is not None and value != ""
        conf = getattr(field, "confidence", None)
        source = getattr(field, "source", None) or "-"
        page = getattr(field, "source_page", None)
        derived = bool(getattr(field, "derived", False))
        if settings.LOG_FIELD_VALUES:
            logger.info(
                "extraction_field document_id=%s key=%s present=%s conf=%s "
                "source=%s page=%s derived=%s value=%s",
                document_id,
                key,
                present,
                f"{conf:.3f}" if conf is not None else "-",
                source,
                page if page is not None else "-",
                derived,
                _fmt_value(value),
            )
        else:
            logger.info(
                "extraction_field document_id=%s key=%s present=%s conf=%s "
                "source=%s page=%s derived=%s",
                document_id,
                key,
                present,
                f"{conf:.3f}" if conf is not None else "-",
                source,
                page if page is not None else "-",
                derived,
            )


def log_stage(logger: logging.Logger, name: str, ms: float) -> None:
    """Pipeline stage timing — debug-only when lean logs are on."""
    if settings.LOG_LEAN and not settings.LOG_VERBOSE:
        logger.debug("pipeline_stage stage=%s ms=%.1f", name, ms)
    else:
        logger.info("pipeline_stage stage=%s ms=%.1f", name, ms)
