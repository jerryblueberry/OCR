"""Lean, human-friendly per-request terminal logs (OCR → LLM → FINAL)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.core.logging import field_counts, get_logger

logger = get_logger("app.request")

_RULE = "─" * 44


def _section(title: str) -> str:
    # e.g. "── OCR ─────────────────────────────────"
    pad = max(0, len(_RULE) - 4 - len(title))
    return f"── {title} " + ("─" * pad)


@dataclass
class RequestTrace:
    """Accumulates one /process job and prints a compact summary at the end."""

    document_id: str = "-"
    hinted_type: str | None = None
    use_llm: bool = False
    use_llm_rag: bool | None = None
    force: bool = False
    cache_hit: bool = False
    url_hash: str = "-"
    # OCR
    text_source: str | None = None
    pages: int | None = None
    download_ms: float | None = None
    extract_ms: float | None = None
    # Result
    document_type: str | None = None
    status: str | None = None
    compliance: str | None = None
    found: int = 0
    missing: int = 0
    missing_keys: list[str] = field(default_factory=list)
    filled_keys: list[str] = field(default_factory=list)
    warning_codes: list[str] = field(default_factory=list)
    total_ms: float | None = None
    # LLM
    llm: dict[str, Any] = field(default_factory=dict)

    def emit(self) -> None:
        if not settings.LOG_LEAN:
            return
        doc = (self.document_id or "-")[:8]
        dtype = self.document_type or self.hinted_type or "-"
        process_bits = (
            f"▶ PROCESS  type={dtype}  use_llm={str(self.use_llm).lower()}  "
            f"force={str(self.force).lower()}"
        )
        if self.cache_hit:
            process_bits += "  cache=hit"
        if (self.llm or {}).get("unseen") or dtype == "unknown":
            process_bits += "  unseen=true"
        lines = [
            _RULE,
            process_bits,
            f"  id={doc}…  {self.url_hash}",
            _section("OCR"),
        ]
        ocr_bits = []
        if self.text_source:
            ocr_bits.append(f"text={self.text_source}")
        if self.pages is not None:
            ocr_bits.append(f"pages={self.pages}")
        if self.download_ms is not None:
            ocr_bits.append(f"download={self.download_ms:.0f}ms")
        if self.extract_ms is not None:
            ocr_bits.append(f"extract={self.extract_ms:.0f}ms")
        lines.append("  " + ("  ".join(ocr_bits) if ocr_bits else "ok"))
        lines.append(f"  fields  found={self.found}  missing={self.missing}")
        if self.missing_keys:
            keys = ", ".join(self.missing_keys[:8])
            if len(self.missing_keys) > 8:
                keys += ", …"
            lines.append(f"  gaps    {keys}")

        lines.append(_section("LLM"))
        lines.extend(_format_llm_lines(self.llm, requested=self.use_llm))

        lines.append(_section("FINAL"))
        total = f"{self.total_ms:.0f}ms" if self.total_ms is not None else "-"
        lines.append(
            f"  status={self.status or '-'}  compliance={self.compliance or '-'}  "
            f"total={total}"
        )
        if self.warning_codes:
            # Drop noisy meta codes from the lean view
            show = [
                c
                for c in self.warning_codes
                if c not in {"PAGES", "TEXT_SOURCE", "CACHE_HIT"}
            ]
            if show:
                lines.append(f"  warnings={','.join(show[:6])}")
        hint = (self.llm or {}).get("user_hint")
        if hint:
            lines.append(f"  hint: {hint}")
        lines.append(_RULE)

        # Single logger call → one readable block in the terminal
        logger.info("\n%s", "\n".join(lines))


def _format_llm_lines(llm: dict[str, Any], *, requested: bool) -> list[str]:
    if not requested:
        return ["  skipped  (use_llm=false — OCR only)"]
    if not llm:
        return ["  skipped  (no llm telemetry)"]
    if not llm.get("invoked") and llm.get("skipped_reason"):
        reason = llm.get("skipped_reason")
        detail = llm.get("error_detail")
        line = f"  skipped  reason={reason}"
        if detail and reason in {
            "model_not_found",
            "unavailable",
            "timeout",
            "auth_failed",
            "rate_limited",
        }:
            line += f"  ({str(detail)[:80]})"
        return [line]

    bits = [
        f"provider={llm.get('provider') or '-'}",
        f"model={llm.get('model') or '-'}",
        f"stack={llm.get('stack') or '-'}",
    ]
    lines = ["  " + "  ".join(bits)]
    accepted = llm.get("accepted_fields") or []
    rejected = llm.get("rejected_fields") or []
    rag = llm.get("rag_examples")
    lines.append(
        f"  filled={','.join(accepted) if accepted else '-'}  "
        f"rejected={','.join(rejected) if rejected else '-'}  "
        f"rag={rag if rag is not None else 0}"
    )
    if llm.get("rag_error"):
        lines.append(f"  rag_error={llm.get('rag_error')}")
    return lines


def missing_field_keys(fields: dict) -> list[str]:
    out: list[str] = []
    for key, item in sorted(fields.items()):
        value = getattr(item, "value", None)
        if value is None or value == "":
            out.append(key)
    return out


def present_field_keys(fields: dict) -> list[str]:
    out: list[str] = []
    for key, item in sorted(fields.items()):
        value = getattr(item, "value", None)
        if value is not None and value != "":
            out.append(key)
    return out


def apply_result_to_trace(
    trace: RequestTrace,
    *,
    result: Any,
    timings: dict[str, float] | None = None,
    text_source: str | None = None,
    pages: int | None = None,
) -> None:
    """Fill OCR/LLM/FINAL slots from a DocumentExtractionResponse-like object."""
    trace.document_id = getattr(result, "document_id", trace.document_id) or trace.document_id
    trace.document_type = getattr(result, "document_type", None) or trace.document_type
    trace.status = getattr(result, "extraction_status", None)
    compliance = getattr(result, "compliance", None)
    if compliance is not None:
        trace.compliance = getattr(compliance, "overall", None)
    fields = getattr(result, "fields", {}) or {}
    counts = field_counts(fields)
    trace.found = counts["found"]
    trace.missing = counts["missing"]
    trace.missing_keys = missing_field_keys(fields)
    trace.filled_keys = present_field_keys(fields)
    warnings = getattr(result, "warnings", None) or []
    trace.warning_codes = sorted(
        {getattr(w, "code", str(w)) for w in warnings if w}
    )
    extras = getattr(result, "extras", None) or {}
    if isinstance(extras, dict):
        assist = extras.get("llm_assist")
        if isinstance(assist, dict):
            trace.llm = dict(assist)
            if extras.get("llm_model") and not trace.llm.get("model"):
                trace.llm["model"] = extras.get("llm_model")
        if extras.get("unseen_document"):
            trace.llm["unseen"] = True
        ctx = extras.get("extraction_context")
        if isinstance(ctx, dict) and ctx.get("unseen_document"):
            trace.llm["unseen"] = True
    if timings:
        if timings.get("total") is not None:
            trace.total_ms = timings.get("total")
        # Keep API-measured download when pipeline reused a local file (0ms).
        dl = timings.get("download")
        if dl is not None and (trace.download_ms is None or float(dl) > 0):
            trace.download_ms = dl
        ex = timings.get("extract")
        if ex is None:
            ex = timings.get("text")
        if ex is not None:
            trace.extract_ms = ex
    if text_source:
        trace.text_source = text_source
    if pages is not None:
        trace.pages = pages
    # Prefer internal timing hints if present on extras.
    if isinstance(extras, dict):
        log_meta = extras.get("_log")
        if isinstance(log_meta, dict):
            if not text_source and log_meta.get("text_source"):
                trace.text_source = log_meta.get("text_source")
            if pages is None and log_meta.get("pages") is not None:
                trace.pages = log_meta.get("pages")
            meta_timings = log_meta.get("timings_ms")
            if isinstance(meta_timings, dict):
                if trace.total_ms is None and meta_timings.get("total") is not None:
                    trace.total_ms = meta_timings.get("total")
                dl = meta_timings.get("download")
                if dl is not None and (trace.download_ms is None or float(dl) > 0):
                    trace.download_ms = dl
                ex = meta_timings.get("extract") or meta_timings.get("text")
                if ex is not None and trace.extract_ms is None:
                    trace.extract_ms = ex


def strip_internal_log_extras(result: Any) -> None:
    """Remove `_log` from response extras so it never reaches clients/DB."""
    extras = getattr(result, "extras", None)
    if isinstance(extras, dict) and "_log" in extras:
        cleaned = dict(extras)
        cleaned.pop("_log", None)
        result.extras = cleaned
