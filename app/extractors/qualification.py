"""Qualification / education-certificate extraction helpers (VET + university)."""

from __future__ import annotations

import re

from app.extractors.base import field
from app.normalisers.dates import normalise_date
from app.normalisers.names import normalise_person_name
from app.schemas.common import ExtractedField, WarningItem

# Soft-split glued OCR around degree keywords before matching.
_GLUE_BEFORE_KEYWORD = re.compile(
    r"(?i)(?<=[a-z)])(?=(?:bachelor|master|doctor|associate|diploma|certificate|ph\.?d|honours?)\b)"
)
_GLUE_BEFORE_UNI = re.compile(
    r"(?<=[a-z])(?=(?:University|College|Institute|Polytechnic)\b)"
)

# OCR confusable spellings → canonical stem for matching.
_OCR_FIXES = (
    (re.compile(r"(?i)\bbacheior\b"), "bachelor"),
    (re.compile(r"(?i)\bbachclor\b"), "bachelor"),
    (re.compile(r"(?i)\bbachelors\b"), "bachelor's"),
    (re.compile(r"(?i)\bmasters\b"), "master's"),
    (re.compile(r"(?i)\bhonors\b"), "honours"),
    (re.compile(r"(?i)\bcompuer\b"), "computer"),
    (re.compile(r"(?i)\bscienee\b"), "science"),
    (re.compile(r"(?i)\bnurslng\b"), "nursing"),
)

_DEGREE_PATTERNS: list[re.Pattern[str]] = [
    # Bachelor/Master/Doctor/Associate of|in Subject [(Honours)]
    re.compile(
        r"(?is)\b("
        r"(?:bachelor|master|doctor|associate)(?:'?s)?\s+(?:of|in)\s+"
        r"[A-Za-z][A-Za-z0-9 ,&\-/]{2,80}"
        r"(?:\s*\([^)]{0,40}honou?rs[^)]{0,20}\))?"
        r")"
    ),
    # Bachelor/Master … Degree in Subject
    re.compile(
        r"(?is)\b("
        r"(?:bachelor|master|doctor|associate)(?:'?s)?\s+degree\s+(?:of|in)\s+"
        r"[A-Za-z][A-Za-z0-9 ,&\-/()]{2,80}"
        r")"
    ),
    # Diploma / Graduate Diploma of Subject
    re.compile(
        r"(?is)\b("
        r"(?:graduate\s+)?diploma\s+(?:of|in)\s+"
        r"[A-Za-z][A-Za-z0-9 ,&\-/()]{2,90}"
        r")"
    ),
    # Associate Degree of|in Subject
    re.compile(
        r"(?is)\b("
        r"associate\s+degree\s+(?:of|in)\s+"
        r"[A-Za-z][A-Za-z0-9 ,&\-/()]{2,90}"
        r")"
    ),
    # Certificate I–IV / 1–8 in Subject
    re.compile(
        r"(?is)\b("
        r"certificate\s+(?:i{1,3}|iv|v|vi|vii|viii|\d{1,2})\s+in\s+"
        r"[A-Za-z][A-Za-z0-9 ,&\-/()]{2,90}"
        r")"
    ),
    # PhD / Doctor of Philosophy [in Subject]
    re.compile(
        r"(?is)\b("
        r"(?:doctor\s+of\s+philosophy|ph\.?d\.?)"
        r"(?:\s+(?:in|of)\s+[A-Za-z][A-Za-z0-9 ,&\-/()]{2,60})?"
        r")"
    ),
    # Glued: BachelorofComputerScience(Honours)
    re.compile(
        r"(?i)\b("
        r"(?:bachelor|master|doctor|associate)(?:'?s)?"
        r"(?:of|in)"
        r"[A-Za-z][A-Za-z0-9&\-/]{4,60}"
        r"(?:\(honou?rs\))?"
        r")"
    ),
]

_DEGREE_LEVEL = re.compile(
    r"(?i)\b("
    r"bachelor(?:'?s)?(?:\s+degree)?|"
    r"master(?:'?s)?(?:\s+degree)?|"
    r"doctor(?:ate)?(?:\s+of\s+philosophy)?|ph\.?d\.?|"
    r"associate(?:\s+degree)?|"
    r"graduate\s+diploma|diploma|"
    r"certificate\s+(?:i{1,3}|iv|v|vi|vii|viii|\d{1,2})"
    r")\b"
)

_UNIVERSITY = re.compile(
    r"(?i)\b([A-Z][A-Za-z&.\- ]{1,60}(?:University|College|Institute|Polytechnic))\b"
)

_BEFORE_CONFERRED = re.compile(
    r"(?is)(?:^|\n)\s*([A-Z][A-Za-z' \-]{2,60})\s*\n\s*"
    r"(?:HAVING\s+COMPLETED|has\s+been\s+awarded|is\s+hereby\s+conferred|"
    r"has\s+satisfied|this\s+is\s+to\s+certify)",
)
_CONFERRED_UPON = re.compile(
    r"(?i)(?:conferred\s+upon|awarded\s+to|awarded\s+upon|hereby\s+conferred\s+upon)\s+"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})"
)

_CERT_NO = re.compile(
    r"(?i)\b(?:Certificate\s+(?:No\.?|Number)|Parchment\s+No\.?|Cert(?:ificate)?\s*#|"
    r"(?<![A-Za-z])No\.?(?![A-Za-z]))\s*[:#]?\s*"
    r"([A-Z0-9][A-Z0-9\-/]{2,24})\b"
)
_MONTH_FRAGMENT = re.compile(
    r"(?i)^(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|"
    r"january|february|march|april|june|july|august|september|"
    r"october|november|december|vember)$"
)

_JUNK_TITLE = re.compile(r"^[^A-Za-z]*$|^.{1,2}$")

_CEREMONIAL_BAD = (
    "having completed",
    "having complied",
    "in testimony",
    "required courses",
    "hereby conferred",
    "affixed our",
    "seal of",
    "second class",
    "first class",
    "lower division",
    "upper division",
    "vice-chancellor",
    "pro-chancellor",
    "registrar",
)

_STOP_TAIL = re.compile(
    r"(?i)\b(?:with\s+(?:second|first|upper|lower)|in\s+testimony|having\s+|"
    r"conferred|awarded\s+on|on\s+the\s+\d|this\s+is\s+to|"
    r"date\s+of|issued|rto\b|national\s+code|chc\d)\b"
)


def _prepare_ocr_text(text: str) -> str:
    """Normalise OCR quirks so degree patterns can match reliably."""
    prepared = text or ""
    for pattern, repl in _OCR_FIXES:
        prepared = pattern.sub(repl, prepared)
    # Insert spaces into CamelCase / glued tokens around degree keywords.
    prepared = _GLUE_BEFORE_KEYWORD.sub(" ", prepared)
    prepared = _GLUE_BEFORE_UNI.sub(" ", prepared)
    # BachelorofComputer → Bachelor of Computer (no \b between of+Computer)
    prepared = re.sub(
        r"(?i)\b(bachelor|master|doctor|associate|diploma|certificate)(of|in)(?=[A-Za-z(])",
        r"\1 \2 ",
        prepared,
    )
    # CamelCase subjects: ComputerScience → Computer Science
    prepared = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", prepared)
    prepared = re.sub(
        r"(?i)([a-z])(\(honou?rs\))",
        r"\1 \2",
        prepared,
    )
    prepared = re.sub(r"\s+", " ", prepared)
    return prepared


def looks_like_qualification_title(value: object) -> bool:
    if value is None:
        return False
    text = value if isinstance(value, str) else str(value)
    text = text.strip()
    if len(text) < 8 or len(text) > 100:
        return False
    if _JUNK_TITLE.match(text):
        return False
    if not re.search(r"[A-Za-z]{4,}", text):
        return False
    lower = text.lower()
    if any(bad in lower for bad in _CEREMONIAL_BAD):
        return False
    keywords = (
        "bachelor",
        "master",
        "doctor",
        "diploma",
        "certificate",
        "associate",
        "phd",
        "ph.d",
        "degree",
        "honours",
        "honors",
    )
    if any(k in lower for k in keywords):
        return True
    return False


def _canonicalise_title(raw: str) -> str:
    title = re.sub(r"\s+", " ", raw).strip(" ,;-:|")
    title = _STOP_TAIL.split(title, maxsplit=1)[0].strip(" ,;-:|")
    # Drop trailing incomplete parenthesis fragments: "Science (Honours"
    if title.count("(") > title.count(")"):
        if re.search(r"(?i)\(honou?rs?$", title):
            title = title + ")"
        else:
            title = title.rsplit("(", 1)[0].strip()
    # Title-case words but keep short connectors and Roman numerals.
    parts: list[str] = []
    for tok in title.split(" "):
        low = tok.lower()
        if low in {"of", "in", "and", "the", "for"}:
            parts.append(low)
        elif re.fullmatch(r"[ivxIVX]{1,5}", tok):
            parts.append(tok.upper())
        elif tok.startswith("(") and tok.endswith(")"):
            inner = tok[1:-1]
            parts.append(f"({inner[:1].upper()}{inner[1:].lower()})" if inner else tok)
        else:
            parts.append(tok[:1].upper() + tok[1:] if tok else tok)
    # Ensure leading award word is capitalised: Bachelor/Master/...
    if parts:
        head = parts[0]
        if head.lower().startswith(("bachelor", "master", "doctor", "associate", "diploma", "certificate")):
            parts[0] = head[:1].upper() + head[1:]
    out = " ".join(parts)
    out = re.sub(r"\s+", " ", out).strip()
    # Normalise common award endings.
    out = re.sub(r"(?i)\bhonors\b", "Honours", out)
    out = re.sub(r"(?i)\(honours\)", "(Honours)", out)
    return out


def _score_title(title: str) -> float:
    """Higher is better — prefer concise, keyword-rich, non-ceremonial titles."""
    lower = title.lower()
    score = 0.0
    if re.search(r"(?i)\b(bachelor|master|doctor|associate)\b", title):
        score += 5.0
    if re.search(r"(?i)\b(diploma|certificate|ph\.?d)\b", title):
        score += 4.0
    if re.search(r"(?i)\b(of|in)\b", title):
        score += 1.5
    if re.search(r"(?i)\bhonou?rs\b", title):
        score += 1.0
    # Prefer medium length exact titles over OCR spills.
    n = len(title)
    if 12 <= n <= 70:
        score += 2.0
    elif n > 70:
        score -= (n - 70) / 20.0
    if any(bad in lower for bad in _CEREMONIAL_BAD):
        score -= 5.0
    # Subject word after of/in
    if re.search(r"(?i)\b(?:of|in)\s+[A-Za-z]{3,}", title):
        score += 1.5
    return score


def find_degree_title(text: str) -> str | None:
    """Extract the best degree / qualification title from OCR text."""
    prepared = _prepare_ocr_text(text)
    candidates: list[str] = []
    for pattern in _DEGREE_PATTERNS:
        for match in pattern.finditer(prepared):
            raw = match.group(1)
            title = _canonicalise_title(raw)
            if looks_like_qualification_title(title):
                candidates.append(title)
    if not candidates:
        # Also try original text in case soft-split hurt a clean match.
        for pattern in _DEGREE_PATTERNS:
            match = pattern.search(text or "")
            if not match:
                continue
            title = _canonicalise_title(match.group(1))
            if looks_like_qualification_title(title):
                candidates.append(title)
    if not candidates:
        return None
    # Deduplicate case-insensitively, keep best score.
    best: dict[str, str] = {}
    for cand in candidates:
        key = cand.lower()
        prev = best.get(key)
        if prev is None or _score_title(cand) > _score_title(prev):
            best[key] = cand
    ranked = sorted(best.values(), key=_score_title, reverse=True)
    return ranked[0] if ranked else None


def find_degree_level(text: str, title: str | None = None) -> str | None:
    source = _prepare_ocr_text(title or text or "")
    match = _DEGREE_LEVEL.search(source)
    if not match:
        return None
    raw = match.group(1).strip()
    lower = raw.lower().replace("'", "")
    if lower.startswith("bachelor"):
        return "Bachelor"
    if lower.startswith("master"):
        return "Master"
    if "ph" in lower or lower.startswith("doctor"):
        return "Doctorate"
    if lower.startswith("associate"):
        return "Associate"
    if "graduate diploma" in lower:
        return "Graduate Diploma"
    if lower.startswith("diploma"):
        return "Diploma"
    if lower.startswith("certificate"):
        return (
            re.sub(r"\s+", " ", raw)
            .title()
            .replace("Iii", "III")
            .replace("Ii", "II")
            .replace("Iv", "IV")
        )
    return raw.title()


def enrich_qualification_fields(
    text: str,
    fields: dict[str, ExtractedField],
    *,
    source_page: int | None = 1,
) -> list[WarningItem]:
    """Fill / repair qualification fields from whole-document patterns."""
    warnings: list[WarningItem] = []

    title = find_degree_title(text)
    current = fields.get("qualification_title")
    current_val = None if current is None else current.value
    current_str = str(current_val).strip() if current_val is not None else None

    # Prefer scored patterned title whenever it is clearly better / cleaner.
    use_patterned = False
    if title:
        if current_str is None:
            use_patterned = True
        elif not looks_like_qualification_title(current_str):
            use_patterned = True
        elif _score_title(title) >= _score_title(current_str) + 0.5:
            use_patterned = True
        elif find_degree_title(current_str) == title:
            # Canonicalise even when already roughly correct.
            use_patterned = current_str != title

    if use_patterned and title:
        fields["qualification_title"] = field(
            title,
            raw_text=title,
            confidence=0.92,
            source_page=source_page,
            source="ocr",
        )
        if current_str and current_str != title:
            warnings.append(
                WarningItem(
                    code="TITLE_RECOVERED",
                    field="qualification_title",
                    message="Replaced noisy qualification_title with patterned degree title",
                )
            )
    elif current_str is not None and not looks_like_qualification_title(current_str):
        fields["qualification_title"] = field(
            None,
            raw_text=current_str,
            confidence=0.2,
            source_page=source_page,
        )
        warnings.append(
            WarningItem(
                code="TITLE_REJECTED",
                field="qualification_title",
                message="Rejected implausible qualification_title",
            )
        )

    final_title = fields.get("qualification_title")
    title_value = None if final_title is None else final_title.value
    level = find_degree_level(text, str(title_value) if title_value else None)
    if level:
        fields["degree_level"] = field(
            level,
            raw_text=level,
            confidence=0.9,
            source_page=source_page,
            source="derived",
            derived=True,
        )

    name_field = fields.get("full_name")
    if name_field is None or name_field.value is None:
        name_match = _CONFERRED_UPON.search(text) or _BEFORE_CONFERRED.search(text)
        if name_match:
            raw_name = name_match.group(1).strip()
            # Stop before degree / ceremony words if the capture over-reaches.
            raw_name = re.split(
                r"(?i)\b(?:the\s+degree|bachelor|master|doctor|diploma|certificate)\b",
                raw_name,
                maxsplit=1,
            )[0].strip(" -")
            normalised = normalise_person_name(raw_name)
            if normalised and len(normalised.split()) >= 2:
                fields["full_name"] = field(
                    normalised,
                    raw_text=raw_name,
                    confidence=0.85,
                    source_page=source_page,
                    source="ocr",
                )

    issue = fields.get("issue_date")
    if issue is None or issue.value is None:
        date_match = re.search(
            r"(?i)\b("
            r"\d{1,2}(?:st|nd|rd|th)?\s*[A-Za-z]{3,9}\s*\d{4}"
            r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
            r")\b",
            text,
        )
        if date_match:
            raw_date = date_match.group(1)
            raw_date = re.sub(
                r"(?i)(\d{1,2})(?:st|nd|rd|th)?\s*([A-Za-z]{3,9})\s*(\d{4})",
                r"\1 \2 \3",
                raw_date,
            )
            raw_date = re.sub(r"\s+", " ", raw_date).strip()
            normalised, _date_warnings = normalise_date(raw_date)
            if normalised:
                fields["issue_date"] = field(
                    normalised,
                    raw_text=date_match.group(1),
                    confidence=0.8,
                    source_page=source_page,
                    source="ocr",
                )

    body = fields.get("issuing_body")
    body_val = None if body is None else body.value
    body_ok = isinstance(body_val, str) and bool(
        re.search(r"(?i)\b(university|college|institute|polytechnic|rto)\b", body_val)
    )
    if not body_ok:
        uni = _UNIVERSITY.search(_prepare_ocr_text(text))
        if uni is None:
            uni = _UNIVERSITY.search(text)
        if uni:
            fields["issuing_body"] = field(
                re.sub(r"\s+", " ", uni.group(1)).strip(),
                raw_text=uni.group(1).strip(),
                confidence=0.8,
                source_page=source_page,
                source="ocr",
            )

    cert = fields.get("certificate_number")
    cert_val = None if cert is None else str(cert.value or "")
    cert_bad = (
        not cert_val
        or not re.search(r"\d", cert_val)
        or bool(_MONTH_FRAGMENT.fullmatch(cert_val.strip()))
    )
    if cert_bad:
        num = _CERT_NO.search(text)
        if num:
            fields["certificate_number"] = field(
                num.group(1).upper(),
                raw_text=num.group(1),
                confidence=0.85,
                source_page=source_page,
                source="ocr",
            )

    return warnings
