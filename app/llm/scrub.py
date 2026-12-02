"""RAG hygiene: scrub PII from few-shot prompts and normalise embedding text.

Best practice for this OCR pipeline:
1. OCR specialised extractors fill what they can.
2. LLM gap-fills empty fields only, grounded in this document's OCR.
3. RAG few-shot teaches *patterns* (labels / layout), never supplies values to copy.
4. Embeddings match document structure, not specific IDs/emails/phones.
"""

from __future__ import annotations

import re
from typing import Any

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_PHONE = re.compile(
    r"(?<!\w)(?:\+?61|0)\s*(?:\(?\d{1,4}\)?[\s\-]*){2,4}\d{2,4}(?!\w)"
)
_LONG_DIGITS = re.compile(r"\b\d[\d\s\-/]{4,}\d\b")
_CARDISH = re.compile(r"\b[A-Z]{1,4}\d{4,}[A-Z0-9]*\b", re.I)
_LABELED_NAME = re.compile(
    r"(?i)\b("
    r"(?:full\s*name|given\s*names?|surname|family\s*name|first\s*name|"
    r"policyholder|insured(?:\s+person|\s+name)?|applicant|participant|"
    r"card\s*holder|worker\s*name|declarant|name)"
    r"\s*[:\-]\s*)"
    r"([A-Za-z][A-Za-z'\-]*(?:\s+[A-Za-z][A-Za-z'\-]*){0,4})"
)
_WHITESPACE = re.compile(r"\s+")
# Structural tokens kept for retrieval (labels / doc words).
_KEEP_TOKEN = re.compile(r"[a-z]{2,}", re.I)


def scrub_ocr_snippet(text: str | None, *, max_chars: int = 1500) -> str:
    """Redact emails, phones, labeled names, and long IDs from OCR snippets."""
    raw = (text or "").strip()
    if not raw:
        return ""
    out = _EMAIL.sub("[EMAIL]", raw)
    out = _PHONE.sub("[PHONE]", out)
    out = _LABELED_NAME.sub(r"\1[NAME]", out)
    out = _LONG_DIGITS.sub("[ID]", out)
    out = _CARDISH.sub("[ID]", out)
    out = _WHITESPACE.sub(" ", out).strip()
    return out[: max(0, max_chars)]


def scrub_fields_for_prompt(fields: dict[str, Any] | None) -> dict[str, str]:
    """
    Replace concrete values with placeholders so the LLM cannot copy them.

    Keys stay so few-shot shows which fields a similar doc typically has.
    """
    clean: dict[str, str] = {}
    for key in sorted((fields or {}).keys()):
        if not key:
            continue
        clean[str(key)] = "<REDACTED>"
    return clean


def few_shot_for_prompt(examples: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Slim, scrubbed few-shot rows safe to inject into LLM prompts."""
    slim: list[dict[str, Any]] = []
    for ex in (examples or [])[:3]:
        fields = ex.get("fields") or {}
        slim.append(
            {
                "document_type": ex.get("document_type"),
                "ocr_snippet": scrub_ocr_snippet(str(ex.get("ocr_snippet") or "")),
                "field_keys": sorted(str(k) for k in fields.keys()),
                "fields": scrub_fields_for_prompt(fields if isinstance(fields, dict) else {}),
            }
        )
    return slim


def normalize_for_embedding(text: str | None) -> str:
    """
    Structural bag for hashing embeddings: drop IDs/emails/phones, keep words.

    Similar document layouts cluster together without overfitting to a
    specific policy/licence number from a prior example.
    """
    scrubbed = scrub_ocr_snippet(text, max_chars=8000).lower()
    tokens = _KEEP_TOKEN.findall(scrubbed)
    # Drop ultra-common filler that adds noise to hashing collisions.
    stop = {
        "the",
        "and",
        "for",
        "with",
        "this",
        "that",
        "from",
        "your",
        "have",
        "been",
        "were",
        "are",
        "was",
        "will",
        "shall",
    }
    kept = [t for t in tokens if t not in stop]
    return " ".join(kept)
