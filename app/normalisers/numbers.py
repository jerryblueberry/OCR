from __future__ import annotations

import re


def normalise_document_number(raw: str | None, *, keep_hyphen: bool = False) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().upper()
    if keep_hyphen:
        text = re.sub(r"[^A-Z0-9\-]", "", text)
    else:
        text = re.sub(r"[^A-Z0-9]", "", text)
    return text or None


def normalise_unit_code(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = re.sub(r"[^A-Za-z0-9]", "", str(raw)).upper()
    # OCR noise repair in code context
    repaired = (
        text.replace("O", "0")
        if text.startswith("HLTAID") and any(ch.isdigit() for ch in text)
        else text
    )
    # Only replace O→0 in the numeric suffix.
    m = re.fullmatch(r"(HLTAID)([0-9O]{3})", repaired)
    if m:
        return m.group(1) + m.group(2).replace("O", "0")
    return text or None


def normalise_unit_codes(values: list[str] | None) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    for value in values:
        code = normalise_unit_code(value)
        if code and code not in out:
            out.append(code)
    return out
