"""First Aid / CPR certificate extractor (registry-driven)."""

from __future__ import annotations

import calendar
import re
from datetime import date

from typing import TYPE_CHECKING

from app.extractors.base import empty_fields, field
from app.extractors.label_anchored import best_candidate, find_label_value
from app.normalisers.dates import format_date_au, normalise_date, parse_iso_date
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_unit_codes
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

if TYPE_CHECKING:
    from app.ocr.page_layout import PageLayout

# Allow glued OCR like HLTAID009HLTAID011 (no boundary between codes).
_UNIT_RE = re.compile(r"HLTAID0\d{2}", re.IGNORECASE)


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def extract_first_aid_fields(
    text: str,
    source_page: int | None = 1,
    layout: PageLayout | None = None,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("first_aid_certificate")
    assert spec is not None
    fields = empty_fields(list(spec.fields.keys()), source_page=source_page)
    warnings: list[WarningItem] = []

    # full_name
    name_labels = spec.fields["full_name"].labels
    name_cand = best_candidate(
        find_label_value(text, name_labels, layout=layout),
        field_key="full_name",
        field_type="person_name",
        known_labels=name_labels,
    )
    if name_cand:
        # Trim trailing unit/course words from name capture.
        raw_name = re.split(
            r"\b(?:has\s+attained|completed|provide|hltaid|statement)\b",
            name_cand.raw,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip(" -")
        fields["full_name"] = field(
            normalise_person_name(raw_name),
            raw_text=raw_name,
            confidence=name_cand.score,
            source_page=name_cand.source_page or source_page,
            bbox=name_cand.bbox,
            source="ocr",
        )

    # unit codes
    codes = [m.group(0).upper() for m in _UNIT_RE.finditer(text)]
    codes = normalise_unit_codes(codes)
    fields["unit_codes"] = field(
        codes or None,
        raw_text=", ".join(codes) if codes else None,
        confidence=0.9 if codes else 0.0,
        source_page=source_page,
    )

    # unit titles (simple phrase presence)
    titles: list[str] = []
    for phrase in [
        "Provide First Aid",
        "Provide Cardiopulmonary Resuscitation",
        "Provide First Aid in an Education and Care Setting",
        "Provide Basic Emergency Life Support",
    ]:
        if phrase.lower() in text.lower():
            titles.append(phrase)
    fields["unit_titles"] = field(
        titles or None,
        raw_text="; ".join(titles) if titles else None,
        confidence=0.75 if titles else 0.0,
        source_page=source_page,
    )

    # issue date
    issue_cand = best_candidate(
        find_label_value(
            text, spec.fields["issue_date"].labels, layout=layout
        ),
        field_key="issue_date",
        field_type="date",
        known_labels=spec.fields["issue_date"].labels,
    )
    if issue_cand:
        date_raw = issue_cand.raw
        date_match = re.search(
            r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|[0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})",
            issue_cand.raw,
        )
        if date_match:
            date_raw = date_match.group(1)
        iso, date_warnings = normalise_date(date_raw)
        for code in date_warnings:
            warnings.append(
                WarningItem(code=code, field="issue_date", message=f"Issue date: {code}")
            )
        fields["issue_date"] = field(
            iso,
            raw_text=date_raw,
            confidence=0.85 if iso else 0.3,
            source_page=issue_cand.source_page or source_page,
            bbox=issue_cand.bbox,
            source="ocr",
        )
    else:
        # Pattern-only date near "issue"/"completed"
        loose = re.search(
            r"(?:issued|completed|issue date)[^\d]{0,20}"
            r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|[0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4})",
            text,
            flags=re.IGNORECASE,
        )
        if loose:
            iso, date_warnings = normalise_date(loose.group(1))
            fields["issue_date"] = field(
                iso,
                raw_text=loose.group(1),
                confidence=0.65 if iso else 0.2,
                source_page=source_page,
            )

    # issuing body / rto / certificate number
    for key in ("issuing_body", "rto_number", "certificate_number"):
        cand = best_candidate(
            find_label_value(text, spec.fields[key].labels, layout=layout),
            field_key=key,
            known_labels=spec.fields[key].labels,
        )
        if cand:
            value = cand.raw.strip()
            if key == "rto_number":
                value = re.sub(r"[^0-9]", "", value) or value
            fields[key] = field(
                value,
                raw_text=cand.raw,
                confidence=cand.score,
                source_page=cand.source_page or source_page,
                bbox=cand.bbox,
                source="ocr",
            )

    # Derive expiry when missing
    issue_iso = fields["issue_date"].value
    if fields["expiry_date"].value is None and issue_iso:
        issue = parse_iso_date(str(issue_iso))
        if issue:
            months = 12 if codes and set(codes) <= {"HLTAID009"} else 36
            derived = _add_months(issue, months)
            fields["expiry_date"] = field(
                format_date_au(derived),
                raw_text=None,
                confidence=0.55,
                source_page=source_page,
                derived=True,
            )
            warnings.append(
                WarningItem(
                    code="EXPIRY_DERIVED",
                    field="expiry_date",
                    message=f"Expiry derived as issue_date + {months} months",
                )
            )

    return fields, warnings
