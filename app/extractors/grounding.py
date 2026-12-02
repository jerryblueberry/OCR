"""Global grounding: every extracted value must appear in OCR/PDF text."""

from __future__ import annotations

import re

from app.schemas.common import ExtractedField, WarningItem

_SKIP_SOURCES = frozenset({"derived", "human_correction"})

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.I)

# Normalised codes that appear in text as long-form names.
_VALUE_ALIASES: dict[str, tuple[str, ...]] = {
    "nsw": ("nsw", "new south wales"),
    "vic": ("vic", "victoria"),
    "qld": ("qld", "queensland"),
    "wa": ("wa", "western australia", "w.a", "dotdirect"),
    "sa": ("sa", "south australia"),
    "tas": ("tas", "tasmania"),
    "nt": ("nt", "northern territory"),
    "act": ("act", "australian capital territory"),
    "cleared": ("cleared", "clearance", "clear"),
    "not_cleared": ("not cleared", "not_cleared", "ineligible", "excluded"),
    "transport for nsw": (
        "transport for nsw",
        "tfnsw",
        "new south wales",
        "nsw",
        "driver licence",
    ),
    "vicroads": ("vicroads", "victoria", "vic"),
    "tmr queensland": ("tmr", "queensland", "qld", "transport and main roads"),
    "dot western australia": (
        "dot western australia",
        "western australia",
        "department of transport",
    ),
    "service sa": ("service sa", "south australia", "sa"),
    "service tasmania": ("service tasmania", "tasmania", "tas"),
    "mvr northern territory": (
        "mvr northern territory",
        "northern territory",
        "nt",
    ),
    "access canberra": ("access canberra", "australian capital territory", "act"),
    "ntsa": ("ntsa", "national transport", "kenya", "jamhuri"),
    "dvla": ("dvla", "united kingdom", "driving licence", "uk"),
    "nzta": ("nzta", "waka kotahi", "new zealand"),
    "australia": (
        "australia",
        "australian",
        "new south wales",
        "western australia",
        "victoria",
        "queensland",
        "south australia",
        "tasmania",
        "northern territory",
        "australian capital territory",
        # State codes on AU docs imply country when extractors default it.
        "nsw",
        "vic",
        "qld",
        "wa",
        "sa",
        "tas",
        "nt",
        "act",
        # Common AU insurers / product phrases on Certificate of Currency.
        "aami",
        "allianz",
        "nrma",
        "rac insurance",
        "budget direct",
        "youi",
        "qbe",
        "gio",
        "hdi",
        "cgu",
        "certificate of currency",
        "public liability",
        "professional indemnity",
        "ndis",
        "worker screening",
    ),
}


def is_grounded(value: object, flat_lower: str) -> bool:
    """Require the value (or a known alias) to appear in source text."""
    if value is None:
        return True
    if isinstance(value, list):
        return all(is_grounded(v, flat_lower) for v in value) if value else False
    if isinstance(value, dict):
        parts = [v for v in value.values() if isinstance(v, str) and v.strip()]
        return all(is_grounded(v, flat_lower) for v in parts) if parts else False
    if isinstance(value, bool):
        return True
    text = str(value).strip()
    if not text:
        return False

    lower = re.sub(r"<[^>]+>", " ", text.lower())
    lower = re.sub(r"\s+", " ", lower).strip()
    # Short codes / licence classes — whole-token match.
    if len(lower) <= 3:
        if re.search(rf"(?<![a-z0-9]){re.escape(lower)}(?![a-z0-9])", flat_lower):
            return True
        aliases = _VALUE_ALIASES.get(lower, ())
        return any(a in flat_lower for a in aliases)

    compact = re.sub(r"[\s\-/\.]", "", lower)
    flat_compact = re.sub(r"[\s\-/\.]", "", flat_lower)
    if len(compact) >= 4 and compact in flat_compact:
        return True

    aliases = _VALUE_ALIASES.get(lower, ())
    if any(a in flat_lower for a in aliases):
        return True

    tokens = _TOKEN_RE.findall(lower)
    if not tokens:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(lower)}(?![a-z0-9])", flat_lower))
    hits = sum(1 for t in tokens if t in flat_lower)
    return hits >= max(1, (len(tokens) + 1) // 2)


def apply_global_grounding(
    fields: dict[str, ExtractedField],
    text: str,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    """
    Null out ungrounded values (except derived / human corrections).

    Emits UNGROUNDED_VALUE so status becomes needs_review rather than wrong completed.
    """
    flat = re.sub(r"\s+", " ", (text or "").lower())
    warnings: list[WarningItem] = []
    out = dict(fields)
    for key, field in fields.items():
        if field is None or field.value is None:
            continue
        if field.derived or (field.source or "") in _SKIP_SOURCES:
            continue
        if is_grounded(field.value, flat):
            continue
        if field.raw_text and is_grounded(field.raw_text, flat):
            continue
        warnings.append(
            WarningItem(
                code="UNGROUNDED_VALUE",
                field=key,
                message=f"Extracted value for {key} not found in source text",
            )
        )
        out[key] = field.model_copy(
            update={"value": None, "confidence": min(field.confidence or 0.0, 0.3)}
        )
    return out, warnings
