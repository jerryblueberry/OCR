"""AU state vehicle registration certificate extractor."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_SEP = r"(?:\s+is)?\s*[:\-|=]?\s*"
_DATE = (
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)

# Avoid "registered operator of this vehicle" boilerplate on NSW digital samples.
_OPERATOR_RE = re.compile(
    r"(?i)(?:registered\s+operator(?:\s+details)?|owner)"
    r"(?!\s+of\b)"
    rf"{_SEP}([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){{1,5}})"
)
_NAME_LINE_RE = re.compile(
    rf"(?i)(?:^|\b)name{_SEP}"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,4})"
)
_REGO_RE = re.compile(
    r"(?i)(?:registration\s+number|number\s+plate|plate(?:\s+number)?|\brego\b)"
    rf"{_SEP}([A-Z0-9]{{5,8}})\b"
)
_MAKE_MODEL_RE = re.compile(
    r"(?i)make{_SEP}([A-Za-z0-9\- ]{2,30}?)"
    r"(?:\s+model{_SEP}([A-Za-z0-9\- ]{1,30}?))?"
    r"(?:\s+year{_SEP}(\d{4}))?"
)
# NSW digital: "Year / Colour / Make / Model / Shape 2020 WHITE HINO …"
_YEAR_COLOUR_MAKE_RE = re.compile(
    r"(?i)year\s*/\s*colour\s*/\s*make\s*/\s*model(?:\s*/\s*shape)?"
    rf"{_SEP}(\d{{4}})\s+([A-Z0-9][A-Za-z0-9\- /]{{2,80}}?)(?=\s*[—\-]|\s+Registration|\s+TOP|\s*$)"
)
_YEAR_RE = re.compile(rf"(?i)(?:year(?:\s+of\s+manufacture)?){_SEP}(\d{{4}})\b")
_EXPIRY_RE = re.compile(
    rf"(?i)(?:registration\s+expiry(?:\s+date)?|expiry(?:\s+date)?|valid\s+to)"
    rf"{_SEP}{_DATE}"
)
_STATE_PATTERNS: list[tuple[str, str]] = [
    (r"\bnew\s+south\s+wales\b|\bnsw\b", "NSW"),
    (r"\bvictoria\b|\bvic\b", "VIC"),
    (r"\bqueensland\b|\bqld\b", "QLD"),
    (r"\bwestern\s+australia\b|\bwa\b", "WA"),
    (r"\bsouth\s+australia\b|\bsa\b", "SA"),
    (r"\btasmania\b|\btas\b", "TAS"),
    (r"\bnorthern\s+territory\b|\bnt\b", "NT"),
    (r"\baustralian\s+capital\s+territory\b|\bact\b", "ACT"),
]

_BAD_NAME_FRAGMENTS = (
    "this vehicle",
    "of this",
    "registered operator",
    "certificate of",
    "service nsw",
    "garaging",
    "address",
    "if any",
    "details on",
    "ownership",
)
_LABEL_TOKENS = {
    "name",
    "names",
    "address",
    "garaging",
    "customer",
    "registration",
    "certificate",
    "details",
    "operator",
    "vehicle",
}


def _clean_name(raw: str) -> str | None:
    text = re.split(
        r"(?i)\b(?:Registration|Make|Model|Year|Expiry|Plate|NSW|VIC|QLD|"
        r"Garaging|Address|Customer|Certificate|MyService)\b",
        raw,
        maxsplit=1,
    )[0].strip(" -.'")
    # Drop OCR junk tokens / leading field labels.
    text = re.sub(r"[^A-Za-z'\-\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    tokens = [t for t in text.split() if t.lower() not in _LABEL_TOKENS]
    text = " ".join(tokens).strip()
    if len(text.split()) < 2:
        return None
    low = text.lower()
    if any(bad in low for bad in _BAD_NAME_FRAGMENTS):
        return None
    # Require mostly title-case / alpha person tokens (reject boilerplate sentences).
    if sum(1 for t in text.split() if t[:1].islower()) > 1:
        return None
    return text


def extract_vehicle_registration_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("vehicle_registration")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "vehicle_registration",
        "document_number",
        "vehicle_description",
        "vehicle_year",
        "expiry_date",
        "state_or_territory",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()
    lower = normalized.lower()

    # Prefer explicit "Name …" lines (NSW digital) over operator boilerplate.
    name_raw: str | None = None
    for match in _NAME_LINE_RE.finditer(normalized):
        candidate = _clean_name(match.group(1))
        if candidate:
            name_raw = candidate
            break
    if not name_raw:
        op = _OPERATOR_RE.search(normalized)
        if op:
            name_raw = _clean_name(op.group(1))
    if name_raw:
        fields["full_name"] = field(
            normalise_person_name(name_raw),
            raw_text=name_raw,
            confidence=0.9,
            source_page=source_page,
        )

    rego = _REGO_RE.search(normalized)
    if rego:
        value = normalise_document_number(rego.group(1)) or rego.group(1).upper()
        fields["vehicle_registration"] = field(
            value, raw_text=rego.group(1), confidence=0.92, source_page=source_page
        )
        if "document_number" in fields:
            fields["document_number"] = field(
                value,
                raw_text=rego.group(1),
                confidence=0.9,
                source_page=source_page,
                derived=True,
            )

    parts: list[str] = []
    year = None
    ycm = _YEAR_COLOUR_MAKE_RE.search(normalized)
    if ycm:
        year = ycm.group(1)
        desc = re.sub(r"\s+", " ", ycm.group(2)).strip(" -—.")
        # Prefer make/model words after colour if present.
        parts = [desc]
    else:
        mm = _MAKE_MODEL_RE.search(normalized)
        if mm:
            make = (mm.group(1) or "").strip()
            model = (
                (mm.group(2) or "").strip()
                if mm.lastindex and mm.lastindex >= 2
                else ""
            )
            year = mm.group(3) if mm.lastindex and mm.lastindex >= 3 else None
            if make and not make.lower().startswith("model"):
                parts.append(make)
            if model:
                parts.append(model)
    if not year:
        y = _YEAR_RE.search(normalized)
        if y and not re.search(
            r"(?i)year\s*/\s*colour", normalized[max(0, y.start() - 20) : y.end()]
        ):
            # Avoid mistaking the "Year / Colour" label year capture alone elsewhere.
            year = y.group(1)
    if year and re.fullmatch(r"\d{4}", year) and "vehicle_year" in fields:
        fields["vehicle_year"] = field(
            year, raw_text=year, confidence=0.9, source_page=source_page
        )
        if year not in " ".join(parts):
            parts.insert(0, year)
    if parts and "vehicle_description" in fields:
        desc = " ".join(parts)
        # Guard against label leakage.
        if "year / colour" not in desc.lower() and len(desc) <= 120:
            fields["vehicle_description"] = field(
                desc, raw_text=desc, confidence=0.88, source_page=source_page
            )

    exp = _EXPIRY_RE.search(normalized)
    if exp:
        iso, date_warnings = normalise_date(exp.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="expiry_date", message=code))
        fields["expiry_date"] = field(
            iso,
            raw_text=exp.group(1),
            confidence=0.9 if iso else 0.35,
            source_page=source_page,
        )

    for pattern, code in _STATE_PATTERNS:
        if re.search(pattern, lower):
            fields["state_or_territory"] = field(
                normalise_state_or_territory(code),
                raw_text=code,
                confidence=0.85,
                source_page=source_page,
            )
            fields["country"] = field(
                "Australia",
                raw_text="Australia",
                confidence=0.9,
                source_page=source_page,
            )
            break
    if fields.get("country") and fields["country"].value is None:
        if re.search(
            r"(?i)certificate\s+of\s+registration|vehicle\s+registration", lower
        ):
            fields["country"] = field(
                "Australia",
                raw_text="Australia",
                confidence=0.65,
                source_page=source_page,
            )

    return fields, warnings
