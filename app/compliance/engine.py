"""Compliance verdicts on extracted fields (Aged Care Worker Screening aligned)."""

from __future__ import annotations

import re
from datetime import date

from app.normalisers.dates import parse_iso_date
from app.normalisers.names import normalise_person_name
from app.schemas.common import (
    ComplianceBlock,
    ComplianceCheck,
    ExtractedField,
    WarningItem,
)

_NAME_MATCH_THRESHOLD = 0.55
_EXPIRING_SOON_DAYS = 60
# Legacy / non-aged-care default (rarely used; AecusCare defaults to aged_care).
_POLICE_CHECK_MAX_AGE_DAYS = 365
# Aged Care Rules: police certificate valid for 3 years from date of issue.
_POLICE_CHECK_MAX_AGE_DAYS_AGED_CARE = 3 * 365  # 1095
_NDIS_CLEARANCE_MAX_YEARS = 5

_CLEARANCE_OK = re.compile(
    r"(?i)\b(clearance|cleared|eligible|permitted|approved|no\s+disclosable)\b"
)
_CLEARANCE_BAD = re.compile(
    r"(?i)\b(exclud(?:ed|ion)|suspend(?:ed|sion)|refus(?:ed|al)|cancell?ed|revoked)\b"
)
_NO_DISCLOSABLE = re.compile(
    r"(?i)\bno\s+disclosable(?:\s+court)?\s+outcomes?\b|"
    r"\bnothing\s+to\s+disclose\b|"
    r"\bno\s+disclosable\s+outcomes?\b"
)
_DISCLOSABLE = re.compile(
    r"(?i)\bdisclosable\s+court\s+outcomes?\b|"
    r"\bdisclosable\s+outcomes?\b|"
    r"\bpending\s+(?:criminal\s+)?charges?\b|"
    r"\bconvicted\b|"
    r"\bfindings?\s+of\s+guilt\b"
)


def build_compliance(
    *,
    document_type: str,
    fields: dict[str, ExtractedField],
    worker_registered_name: str | None,
    name_match_score: float | None = None,
    validator_warnings: list[WarningItem] | None = None,
    compliance_profile: str | None = "aged_care",
    provider_program: str | None = None,
) -> ComplianceBlock:
    today = date.today()
    profile = (compliance_profile or "aged_care").strip().lower() or "aged_care"
    program = (provider_program or "standard").strip().lower() or "standard"
    checks: list[ComplianceCheck] = []

    expiry = _date_value(fields, "expiry_date")
    issue = (
        _date_value(fields, "issue_date")
        or _date_value(fields, "grant_date")
        or _date_value(fields, "completion_date")
        or _date_value(fields, "as_at_date")
        or _date_value(fields, "declaration_date")
    )
    dob = _date_value(fields, "date_of_birth")

    is_expired: bool | None = None
    days_to_expiry: int | None = None
    if expiry is not None:
        days_to_expiry = (expiry - today).days
        is_expired = days_to_expiry < 0
        if is_expired:
            checks.append(
                ComplianceCheck(
                    code="DOC_EXPIRED",
                    passed=False,
                    severity="fail",
                    field="expiry_date",
                    message=f"Expired {abs(days_to_expiry)} day(s) ago",
                )
            )
        elif days_to_expiry <= _EXPIRING_SOON_DAYS:
            checks.append(
                ComplianceCheck(
                    code="DOC_EXPIRING_SOON",
                    passed=True,
                    severity="warn",
                    field="expiry_date",
                    message=f"Expires in {days_to_expiry} day(s)",
                )
            )
        else:
            checks.append(
                ComplianceCheck(
                    code="DOC_IN_DATE",
                    passed=True,
                    severity="info",
                    field="expiry_date",
                    message=f"Valid for {days_to_expiry} more day(s)",
                )
            )

    if issue and expiry:
        ok = expiry >= issue
        checks.append(
            ComplianceCheck(
                code="EXPIRY_AFTER_ISSUE",
                passed=ok,
                severity="fail" if not ok else "info",
                field="expiry_date",
                message="Expiry is on/after issue date"
                if ok
                else "Expiry is before issue date",
            )
        )

    if dob is not None:
        age = (today - dob).days // 365
        ok = 16 <= age <= 90
        checks.append(
            ComplianceCheck(
                code="DOB_PLAUSIBLE",
                passed=ok,
                severity="fail" if not ok else "info",
                field="date_of_birth",
                message=f"Age ~{age} years" if ok else f"Implausible age ~{age}",
            )
        )

    score = name_match_score
    if score is None:
        extracted = _str_value(fields, "full_name")
        score = fuzzy_name_match_score(extracted, worker_registered_name)
    name_matches: bool | None = None
    if score is not None:
        name_matches = score >= _NAME_MATCH_THRESHOLD
        checks.append(
            ComplianceCheck(
                code="NAME_MATCHES_WORKER",
                passed=name_matches,
                severity="fail" if not name_matches else "info",
                field="full_name",
                message=f"Name match score {score:.2f}",
            )
        )

    checks.extend(
        _type_specific_checks(
            document_type,
            fields,
            today,
            issue,
            profile=profile,
            program=program,
        )
    )

    # Mirror hard validator failures into compliance severity.
    for warning in validator_warnings or []:
        if warning.code in {"EXPIRED", "DATE_INVALID", "FIELD_MISSING"}:
            if any(c.code == warning.code and c.field == warning.field for c in checks):
                continue
            checks.append(
                ComplianceCheck(
                    code=warning.code,
                    passed=False,
                    severity="fail",
                    field=warning.field,
                    message=warning.message,
                )
            )

    overall = _overall(checks, is_expired)
    return ComplianceBlock(
        is_expired=is_expired,
        days_to_expiry=days_to_expiry,
        name_matches_worker=name_matches,
        name_match_score=score,
        checks=checks,
        overall=overall,
        matched_variant=None,
    )


def fuzzy_name_match_score(
    extracted: str | None,
    registered: str | None,
) -> float | None:
    """Token Jaccard with middle-name / initial / order tolerance."""
    if not extracted or not registered:
        return None
    a = _name_tokens(extracted)
    b = _name_tokens(registered)
    if not a or not b:
        return 0.0
    matched = 0
    used_b: set[int] = set()
    for tok_a in a:
        for i, tok_b in enumerate(b):
            if i in used_b:
                continue
            if tok_a == tok_b or (
                len(tok_a) == 1 and tok_b.startswith(tok_a)
            ) or (len(tok_b) == 1 and tok_a.startswith(tok_b)):
                matched += 1
                used_b.add(i)
                break
    union = len(a) + len(b) - matched
    return round(matched / union, 3) if union else 0.0


def _name_tokens(value: str) -> list[str]:
    # normalise_person_name strips honorifics (Mr/Mrs/…) before Title Case.
    cleaned = normalise_person_name(value) or value
    return re.findall(r"[a-z]+", cleaned.lower())


def _type_specific_checks(
    document_type: str,
    fields: dict[str, ExtractedField],
    today: date,
    issue: date | None,
    *,
    profile: str,
    program: str,
) -> list[ComplianceCheck]:
    checks: list[ComplianceCheck] = []
    aged = profile == "aged_care"

    if document_type == "police_check":
        checks.extend(_police_checks(fields, today, issue, aged=aged, program=program))

    if document_type == "ndis_worker_screening":
        checks.extend(_ndis_checks(fields, today, aged=aged))

    if document_type == "statutory_declaration":
        checks.extend(_statutory_declaration_checks(fields, aged=aged))

    if document_type == "first_aid_certificate":
        codes = fields.get("unit_codes")
        values = codes.value if codes and isinstance(codes.value, list) else []
        upper = {str(v).upper() for v in values}
        has_first_aid = bool(upper & {"HLTAID011", "HLTAID012", "HLTAID014"})
        has_cpr = "HLTAID009" in upper or has_first_aid
        checks.append(
            ComplianceCheck(
                code="FIRST_AID_UNIT",
                passed=has_first_aid or bool(upper),
                severity="warn" if not has_first_aid else "info",
                field="unit_codes",
                message=(
                    "Includes first-aid unit (HLTAID011/012/014)"
                    if has_first_aid
                    else f"Units found: {sorted(upper) or 'none'}"
                ),
            )
        )
        checks.append(
            ComplianceCheck(
                code="CPR_CURRENCY",
                passed=has_cpr,
                severity="warn" if not has_cpr else "info",
                field="unit_codes",
                message="CPR-related unit present" if has_cpr else "No CPR unit detected",
            )
        )

    if document_type == "wwcc":
        number = _str_value(fields, "document_number") or ""
        state = (_str_value(fields, "state_or_territory") or "").upper()
        ok, msg = _wwcc_format_ok(number, state)
        checks.append(
            ComplianceCheck(
                code="WWCC_FORMAT",
                passed=ok,
                severity="warn" if not ok else "info",
                field="document_number",
                message=msg,
            )
        )

    if document_type == "visa_grant":
        status = (_str_value(fields, "status_outcome") or "").lower()
        ok = "granted" in status or "in effect" in status or bool(status)
        checks.append(
            ComplianceCheck(
                code="VISA_STATUS",
                passed=ok,
                severity="warn" if not ok else "info",
                field="status_outcome",
                message=status or "No visa status text",
            )
        )
        conditions = _str_value(fields, "visa_conditions") or ""
        if conditions:
            checks.append(
                ComplianceCheck(
                    code="VISA_CONDITIONS_PRESENT",
                    passed=True,
                    severity="info",
                    field="visa_conditions",
                    message="Conditions extracted — review work rights manually",
                )
            )

    if document_type in {"insurance_policy", "liability_insurance"}:
        start = issue or _date_value(fields, "issue_date")
        end = _date_value(fields, "expiry_date")
        if start and end:
            ok = start <= today <= end
            checks.append(
                ComplianceCheck(
                    code="INSURANCE_COVERS_TODAY",
                    passed=ok,
                    severity="fail" if not ok else "info",
                    field="expiry_date",
                    message="Policy period covers today"
                    if ok
                    else "Policy period does not cover today",
                )
            )

    if document_type == "passport":
        number = _str_value(fields, "passport_number") or _str_value(
            fields, "document_number"
        )
        checks.append(
            ComplianceCheck(
                code="PASSPORT_NUMBER_PRESENT",
                passed=bool(number),
                severity="fail" if not number else "info",
                field="passport_number",
                message="Passport number present" if number else "Missing passport number",
            )
        )

    if document_type == "vehicle_registration":
        rego = _str_value(fields, "vehicle_registration")
        checks.append(
            ComplianceCheck(
                code="REGO_PRESENT",
                passed=bool(rego),
                severity="fail" if not rego else "info",
                field="vehicle_registration",
                message="Registration plate present" if rego else "Missing registration",
            )
        )

    return checks


def _police_checks(
    fields: dict[str, ExtractedField],
    today: date,
    issue: date | None,
    *,
    aged: bool,
    program: str,
) -> list[ComplianceCheck]:
    checks: list[ComplianceCheck] = []
    limit = (
        _POLICE_CHECK_MAX_AGE_DAYS_AGED_CARE if aged else _POLICE_CHECK_MAX_AGE_DAYS
    )
    ref = issue or _date_value(fields, "as_at_date")
    if ref is not None:
        age_days = (today - ref).days
        ok = 0 <= age_days <= limit
        msg = (
            f"Issued {age_days} day(s) ago "
            f"(Aged Care Rules: valid 3 years / {limit} days)"
            if aged
            else f"Issued {age_days} day(s) ago (limit {limit})"
        )
        checks.append(
            ComplianceCheck(
                code="POLICE_CHECK_FRESH",
                passed=ok,
                severity="fail" if not ok else "info",
                field="issue_date",
                message=msg,
            )
        )

    if aged:
        name = _str_value(fields, "full_name")
        checks.append(
            ComplianceCheck(
                code="POLICE_NAME_PRESENT",
                passed=bool(name),
                severity="fail" if not name else "info",
                field="full_name",
                message="Full name present on certificate"
                if name
                else "Missing full name (required for aged care verification)",
            )
        )
        issue_ok = ref is not None
        checks.append(
            ComplianceCheck(
                code="POLICE_ISSUE_DATE_PRESENT",
                passed=issue_ok,
                severity="fail" if not issue_ok else "info",
                field="issue_date",
                message="Date of issue present"
                if issue_ok
                else "Missing date of issue",
            )
        )
        reference = (
            _str_value(fields, "document_number")
            or _str_value(fields, "afp_reference")
            or _str_value(fields, "client_reference")
        )
        checks.append(
            ComplianceCheck(
                code="POLICE_REFERENCE_PRESENT",
                passed=bool(reference),
                severity="fail" if not reference else "info",
                field="document_number",
                message="Reference / certificate number present"
                if reference
                else "Missing reference number",
            )
        )
        dob = _date_value(fields, "date_of_birth")
        checks.append(
            ComplianceCheck(
                code="POLICE_DOB_PRESENT",
                passed=dob is not None,
                severity="warn" if dob is None else "info",
                field="date_of_birth",
                message="Date of birth present"
                if dob is not None
                else "DOB missing — guidance expects name + DOB on police certificates",
            )
        )

        result = (
            _str_value(fields, "result_summary")
            or _str_value(fields, "status_outcome")
            or ""
        )
        if result and not _NO_DISCLOSABLE.search(result) and _DISCLOSABLE.search(result):
            program_note = (
                "Apply CHSP/NATSIFACP Table 1 precluding offences"
                if program in {"chsp", "natsifacp", "chsp_natsifacp"}
                else "Apply Aged Care Rules Table 1 precluding offences"
            )
            checks.append(
                ComplianceCheck(
                    code="POLICE_DISCLOSABLE_OUTCOMES",
                    passed=False,
                    severity="warn",
                    field="result_summary",
                    message=(
                        f"Disclosable outcomes detected — provider review required "
                        f"({program_note}; OCR does not adjudicate employment)"
                    ),
                )
            )
        elif result and _NO_DISCLOSABLE.search(result):
            checks.append(
                ComplianceCheck(
                    code="POLICE_NO_DISCLOSABLE",
                    passed=True,
                    severity="info",
                    field="result_summary",
                    message="No disclosable court outcomes indicated",
                )
            )

    return checks


def _ndis_checks(
    fields: dict[str, ExtractedField],
    today: date,
    *,
    aged: bool,
) -> list[ComplianceCheck]:
    checks: list[ComplianceCheck] = []
    screening_id = _str_value(fields, "worker_screening_id") or _str_value(
        fields, "document_number"
    )
    checks.append(
        ComplianceCheck(
            code="NDIS_ID_PRESENT",
            passed=bool(screening_id),
            severity="fail" if not screening_id else "info",
            field="worker_screening_id",
            message="NDIS Worker Screening ID present"
            if screening_id
            else "Missing NDIS Worker Screening ID",
        )
    )

    status = _str_value(fields, "status_outcome") or _str_value(
        fields, "eligible_to_work"
    ) or ""
    if status:
        if _CLEARANCE_BAD.search(status):
            checks.append(
                ComplianceCheck(
                    code="NDIS_STATUS_CLEARANCE",
                    passed=False,
                    severity="fail",
                    field="status_outcome",
                    message=f"Clearance not valid for work: {status[:80]}",
                )
            )
        elif _CLEARANCE_OK.search(status) or "clear" in status.lower():
            checks.append(
                ComplianceCheck(
                    code="NDIS_STATUS_CLEARANCE",
                    passed=True,
                    severity="info",
                    field="status_outcome",
                    message="Clearance / eligible status indicated",
                )
            )
        else:
            checks.append(
                ComplianceCheck(
                    code="NDIS_STATUS_CLEARANCE",
                    passed=False,
                    severity="warn",
                    field="status_outcome",
                    message=f"Unclear clearance status — review: {status[:80]}",
                )
            )
    elif aged:
        checks.append(
            ComplianceCheck(
                code="NDIS_STATUS_CLEARANCE",
                passed=False,
                severity="warn",
                field="status_outcome",
                message="Missing clearance status text",
            )
        )

    expiry = _date_value(fields, "expiry_date")
    if expiry is not None:
        days = (expiry - today).days
        if days < 0:
            checks.append(
                ComplianceCheck(
                    code="NDIS_CLEARANCE_IN_DATE",
                    passed=False,
                    severity="fail",
                    field="expiry_date",
                    message=f"NDIS clearance expired {abs(days)} day(s) ago",
                )
            )
        elif days <= _EXPIRING_SOON_DAYS:
            checks.append(
                ComplianceCheck(
                    code="NDIS_CLEARANCE_IN_DATE",
                    passed=True,
                    severity="warn",
                    field="expiry_date",
                    message=(
                        f"NDIS clearance expires in {days} day(s) "
                        f"(typically valid {_NDIS_CLEARANCE_MAX_YEARS} years)"
                    ),
                )
            )
        else:
            checks.append(
                ComplianceCheck(
                    code="NDIS_CLEARANCE_IN_DATE",
                    passed=True,
                    severity="info",
                    field="expiry_date",
                    message=(
                        f"NDIS clearance in date ({days} day(s) remaining; "
                        f"typically valid {_NDIS_CLEARANCE_MAX_YEARS} years)"
                    ),
                )
            )
    elif aged:
        checks.append(
            ComplianceCheck(
                code="NDIS_CLEARANCE_IN_DATE",
                passed=False,
                severity="warn",
                field="expiry_date",
                message="Missing NDIS clearance expiry date",
            )
        )

    return checks


def _statutory_declaration_checks(
    fields: dict[str, ExtractedField],
    *,
    aged: bool,
) -> list[ComplianceCheck]:
    checks: list[ComplianceCheck] = []
    name = _str_value(fields, "full_name")
    checks.append(
        ComplianceCheck(
            code="STAT_DEC_NAME_PRESENT",
            passed=bool(name),
            severity="fail" if not name else "info",
            field="full_name",
            message="Declarant name present" if name else "Missing declarant name",
        )
    )
    decl_date = _date_value(fields, "declaration_date") or _date_value(
        fields, "issue_date"
    )
    checks.append(
        ComplianceCheck(
            code="STAT_DEC_DATE_PRESENT",
            passed=decl_date is not None,
            severity="warn" if decl_date is None else "info",
            field="declaration_date",
            message="Declaration date present"
            if decl_date is not None
            else "Missing declaration date",
        )
    )
    if aged:
        checks.append(
            ComplianceCheck(
                code="STAT_DEC_PROVIDER_REVIEW",
                passed=True,
                severity="info",
                field=None,
                message=(
                    "Statutory declaration extracted — host must confirm it is required "
                    "(pending check and/or overseas residency after age 16) and covers "
                    "Table 1 precluding offences"
                ),
            )
        )
    return checks


def _wwcc_format_ok(number: str, state: str) -> tuple[bool, str]:
    compact = re.sub(r"[\s\-]", "", number).upper()
    if not compact:
        return False, "Missing WWCC number"
    patterns = {
        "NSW": r"^(WWC)?\d{7,}[A-Z]?$",
        "VIC": r"^\d{7,}$",
        "QLD": r"^(\d{8,}|(B|C)\d+)$",
        "WA": r"^(\d{7,}|[A-Z]{0,3}\d{6,})$",
        "SA": r"^\d{7,}$",
        "TAS": r"^\d{6,}$",
        "ACT": r"^\d{6,}$",
        "NT": r"^\d{6,}$",
    }
    if state in patterns:
        if re.match(patterns[state], compact):
            return True, f"{state} number format looks valid"
        return False, f"{state} number format unexpected: {compact[:12]}"
    if len(compact) >= 6:
        return True, "Number present (state format not enforced)"
    return False, "Number too short"


def _overall(checks: list[ComplianceCheck], is_expired: bool | None) -> str:
    if is_expired or any(c.severity == "fail" and not c.passed for c in checks):
        return "fail"
    if any(c.severity == "warn" and not c.passed for c in checks) or any(
        c.severity == "warn" and c.passed and c.code.endswith("SOON") for c in checks
    ):
        return "review"
    if any(c.severity == "warn" for c in checks):
        return "review"
    return "pass"


def _date_value(fields: dict[str, ExtractedField], key: str) -> date | None:
    item = fields.get(key)
    if not item or item.value is None:
        return None
    return parse_iso_date(str(item.value))


def _str_value(fields: dict[str, ExtractedField], key: str) -> str | None:
    item = fields.get(key)
    if not item or item.value is None:
        return None
    return str(item.value)
