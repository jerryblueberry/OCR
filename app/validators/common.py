from __future__ import annotations

import re
from datetime import date, timedelta

from app.normalisers.dates import parse_iso_date
from app.schemas.common import ExtractedField, WarningItem

# Known HLTAID unit codes (extend as needed).
_VALID_FIRST_AID_UNITS = frozenset(
    {
        "HLTAID009",
        "HLTAID010",
        "HLTAID011",
        "HLTAID012",
        "HLTAID013",
        "HLTAID014",
        "HLTAID015",
    }
)

# Blocking codes that must never auto-complete.
BLOCKING_WARNING_CODES = frozenset(
    {
        "EXPIRED",
        "DATE_INVALID",
        "FIELD_MISSING",
        "HINT_MISMATCH",
        "NAME_MISMATCH",
        "UNGROUNDED_VALUE",
        "RETAKE_PHOTO",
        "TYPE_UNCERTAIN",
        "TYPE_MISMATCH",
        "UNIT_CODE_INVALID",
        "FIELD_INVALID",
    }
)


def run_validators(
    fields: dict[str, ExtractedField],
    validator_names: list[str],
    *,
    confidence_threshold: float = 0.80,
    required_keys: list[str] | None = None,
) -> list[WarningItem]:
    warnings: list[WarningItem] = []
    today = date.today()
    names = set(validator_names or [])

    issue_raw = None
    issue_field = "issue_date"
    if fields.get("issue_date") and fields["issue_date"].value is not None:
        issue_raw = str(fields["issue_date"].value)
        issue_field = "issue_date"
    elif fields.get("grant_date") and fields["grant_date"].value is not None:
        issue_raw = str(fields["grant_date"].value)
        issue_field = "grant_date"
    elif fields.get("completion_date") and fields["completion_date"].value is not None:
        issue_raw = str(fields["completion_date"].value)
        issue_field = "completion_date"
    issue = parse_iso_date(issue_raw)
    expiry = parse_iso_date(
        str(fields["expiry_date"].value) if fields.get("expiry_date") else None
    )
    dob = parse_iso_date(
        str(fields["date_of_birth"].value) if fields.get("date_of_birth") else None
    )

    # Always-on date cross-checks when both dates exist (cheap safety).
    if issue and expiry and expiry < issue:
        warnings.append(
            WarningItem(
                code="DATE_INVALID",
                field="expiry_date",
                message="Expiry date is before issue date",
            )
        )
    elif "expiry_after_issue" in names and issue and expiry and expiry < issue:
        pass  # already covered

    if issue and issue > today:
        warnings.append(
            WarningItem(
                code="DATE_INVALID",
                field=issue_field,
                message="Issue/completion date is in the future",
            )
        )

    if "expiry_not_expired_soft" in names or "not_expired" in names:
        if expiry and expiry < today:
            warnings.append(
                WarningItem(
                    code="EXPIRED",
                    field="expiry_date",
                    message="Document appears expired",
                )
            )
        elif expiry and expiry <= today + timedelta(days=60):
            warnings.append(
                WarningItem(
                    code="EXPIRING_SOON",
                    field="expiry_date",
                    message="Document expires within 60 days",
                )
            )

    if "dob_plausible" in names and dob:
        age = (today - dob).days // 365
        if age < 16 or age > 90:
            warnings.append(
                WarningItem(
                    code="DATE_INVALID",
                    field="date_of_birth",
                    message="Date of birth implies an implausible age",
                )
            )

    # First-aid / unit code whitelist when field present.
    if "first_aid_units" in names or fields.get("unit_codes"):
        raw_units = fields["unit_codes"].value if fields.get("unit_codes") else None
        units: list[str] = []
        if isinstance(raw_units, list):
            units = [str(u).upper() for u in raw_units]
        elif isinstance(raw_units, str) and raw_units.strip():
            units = [u.strip().upper() for u in re.split(r"[,;\s]+", raw_units) if u.strip()]
        bad = [u for u in units if u.startswith("HLTAID") and u not in _VALID_FIRST_AID_UNITS]
        if bad:
            warnings.append(
                WarningItem(
                    code="UNIT_CODE_INVALID",
                    field="unit_codes",
                    message=f"Unrecognised first-aid unit code(s): {', '.join(bad)}",
                )
            )

    for key in required_keys or []:
        item = fields.get(key)
        if item is None or item.value is None:
            warnings.append(
                WarningItem(
                    code="FIELD_MISSING",
                    field=key,
                    message=f"Required field missing: {key}",
                )
            )
        elif (item.confidence or 0) < confidence_threshold:
            warnings.append(
                WarningItem(
                    code="LOW_OCR_QUALITY",
                    field=key,
                    message=f"Field confidence below threshold ({confidence_threshold})",
                )
            )

    return warnings


def decide_status(
    fields: dict[str, ExtractedField],
    warnings: list[WarningItem],
    *,
    required_keys: list[str],
    confidence_threshold: float,
) -> str:
    codes = {w.code for w in warnings}
    if "TEXT_EXTRACTION_FAILED" in codes or "DOWNLOAD_FAILED" in codes:
        return "failed"
    for key in required_keys:
        item = fields.get(key)
        if item is None or item.value is None:
            return "needs_review"
        if (item.confidence or 0) < confidence_threshold:
            return "needs_review"
    if codes & BLOCKING_WARNING_CODES:
        return "needs_review"
    return "completed"
