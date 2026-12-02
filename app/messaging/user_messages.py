"""Map internal warning/compliance codes to frontend-safe user messages.

Technical `message` stays for logs/debug. `user_message` is what UIs should show.
Never include PII or raw OCR snippets in catalog strings.
"""

from __future__ import annotations

from typing import Literal

from app.schemas.common import (
    ComplianceBlock,
    ComplianceCheck,
    DocumentExtractionResponse,
    UserFacingIssue,
    WarningItem,
)

Severity = Literal["info", "warn", "fail"]

# Codes where a passed check should show a short positive/neutral line.
_PASS_OK_CODES = {
    "NDIS_CLEARANCE_IN_DATE",
    "NDIS_STATUS_CLEARANCE",
    "NDIS_ID_PRESENT",
    "POLICE_CHECK_FRESH",
    "POLICE_NAME_PRESENT",
    "POLICE_ISSUE_DATE_PRESENT",
    "POLICE_REFERENCE_PRESENT",
    "POLICE_DOB_PRESENT",
    "POLICE_NO_DISCLOSABLE",
    "NAME_MATCHES_WORKER",
    "DOB_PLAUSIBLE",
    "EXPIRY_AFTER_ISSUE",
    "INSURANCE_COVERS_TODAY",
    "PASSPORT_NUMBER_PRESENT",
    "REGO_PRESENT",
    "STAT_DEC_NAME_PRESENT",
    "STAT_DEC_DATE_PRESENT",
    "FIRST_AID_UNIT",
    "CPR_CURRENCY",
    "WWCC_FORMAT",
    "VISA_STATUS",
    "DOC_IN_DATE",
}

# code -> (default_severity, user_message for failing / actionable state)
_CATALOG: dict[str, tuple[Severity, str]] = {
    "FIELD_MISSING": (
        "warn",
        "We couldn’t find a required field on this document. Please check the scan or enter it manually.",
    ),
    "FIELD_INVALID": (
        "warn",
        "A field didn’t match the expected format. Please review and correct it.",
    ),
    "EXPIRED": (
        "fail",
        "This document looks expired. Please upload a current certificate.",
    ),
    "DATE_INVALID": (
        "warn",
        "A date on this document couldn’t be read clearly. Please check and correct it.",
    ),
    "DATE_UNPARSEABLE": (
        "warn",
        "A date on this document couldn’t be parsed. Please check and enter it manually.",
    ),
    "UNGROUNDED_VALUE": (
        "warn",
        "We couldn’t verify a value against the document text. Please review before confirming.",
    ),
    "NAME_MISMATCH": (
        "warn",
        "The name on this document doesn’t match the worker’s registered name. Please review.",
    ),
    "NAME_NOT_PERSON": (
        "warn",
        "The text we found doesn’t look like a personal name. Please confirm the name manually.",
    ),
    "TEXT_SOURCE": (
        "info",
        "Text was read from the document.",
    ),
    "PAGES": (
        "info",
        "Page count recorded for this document.",
    ),
    "UNKNOWN_DOCUMENT_TYPE": (
        "warn",
        "We couldn’t recognise this document type. Please choose the correct type or re-upload a clearer copy.",
    ),
    "UNSUPPORTED_DOCUMENT_TYPE": (
        "fail",
        "This document type isn’t supported yet. Please try another document or contact support.",
    ),
    "HINT_MISMATCH": (
        "warn",
        "The document content doesn’t match the expected type. Please confirm the document type.",
    ),
    "TEXT_EXTRACTION_FAILED": (
        "fail",
        "We couldn’t read text from this file. Try a clearer photo or a PDF with selectable text.",
    ),
    "RETAKE_PHOTO": (
        "warn",
        "This photo isn’t clear enough. Please retake it in good light, fill the frame, and avoid glare.",
    ),
    "BLURRY": (
        "warn",
        "The image looks blurry. Please retake a sharper photo.",
    ),
    "LOW_RES": (
        "warn",
        "The image resolution is too low. Please upload a higher-quality photo or PDF.",
    ),
    "GLARE": (
        "warn",
        "There’s glare on the document. Please retake without flash reflection.",
    ),
    "CROPPED": (
        "warn",
        "Part of the document may be cut off. Please retake showing all edges.",
    ),
    "LOCAL_GAPFILL": (
        "info",
        "Some fields were filled from nearby labels on the page — please double-check them.",
    ),
    "LOCAL_LLM_CANDIDATE": (
        "info",
        "Some fields were suggested from the document text by a local assistant — please double-check them.",
    ),
    "LOCAL_LLM_UNAVAILABLE": (
        "info",
        "An optional local assistant was unavailable. Extraction continued with the standard pipeline.",
    ),
    "LOCAL_LLM_TIMEOUT": (
        "info",
        "An optional local assistant timed out. Extraction continued with the standard pipeline.",
    ),
    "LOCAL_LLM_INVALID_OUTPUT": (
        "info",
        "An optional local assistant response was ignored. Extraction continued with the standard pipeline.",
    ),
    "LOCAL_LLM_UNGROUNDED": (
        "warn",
        "A suggested value couldn’t be verified against the document text and was discarded.",
    ),
    "LOCAL_LLM_BUSY": (
        "info",
        "An optional local assistant was busy. Extraction continued with the standard pipeline.",
    ),
    "CACHE_HIT": (
        "info",
        "We reused a recent result for this file.",
    ),
    "EXCLUDED_OR_ADVERSE_OUTCOME": (
        "fail",
        "This screening shows an adverse or excluded outcome. The worker cannot proceed until this is resolved.",
    ),
    "EXPIRY_DERIVED": (
        "info",
        "Expiry was estimated from the issue date and course rules — please confirm it’s correct.",
    ),
    "DOC_EXPIRED": (
        "fail",
        "This document has expired. Please upload a current version.",
    ),
    "DOC_EXPIRING_SOON": (
        "warn",
        "This document expires soon. Consider renewing it before it lapses.",
    ),
    "DOC_IN_DATE": (
        "info",
        "This document is currently in date.",
    ),
    "EXPIRY_AFTER_ISSUE": (
        "fail",
        "The expiry date appears before the issue date. Please check the dates.",
    ),
    "DOB_PLAUSIBLE": (
        "warn",
        "The date of birth looks unusual. Please verify it.",
    ),
    "NAME_MATCHES_WORKER": (
        "fail",
        "The name on the document doesn’t match the worker profile.",
    ),
    "POLICE_CHECK_FRESH": (
        "fail",
        "This police certificate is older than 3 years and isn’t valid for aged care screening. Please obtain a new check.",
    ),
    "POLICE_NAME_PRESENT": (
        "fail",
        "We couldn’t find the person’s full name on the police certificate.",
    ),
    "POLICE_ISSUE_DATE_PRESENT": (
        "fail",
        "We couldn’t find the issue date on the police certificate.",
    ),
    "POLICE_REFERENCE_PRESENT": (
        "fail",
        "We couldn’t find a certificate or reference number on the police check.",
    ),
    "POLICE_DOB_PRESENT": (
        "warn",
        "Date of birth wasn’t found on the police certificate. Please confirm it matches the worker.",
    ),
    "POLICE_DISCLOSABLE_OUTCOMES": (
        "warn",
        "Disclosable outcomes were found. A manager must review this against aged care precluding-offence rules before proceeding.",
    ),
    "POLICE_NO_DISCLOSABLE": (
        "info",
        "No disclosable court outcomes were indicated on this police certificate.",
    ),
    "NDIS_ID_PRESENT": (
        "fail",
        "We couldn’t find an NDIS Worker Screening ID on this clearance.",
    ),
    "NDIS_STATUS_CLEARANCE": (
        "fail",
        "This NDIS screening doesn’t show a valid clearance. Please check the status with the worker.",
    ),
    "NDIS_CLEARANCE_IN_DATE": (
        "fail",
        "This NDIS Worker Screening Clearance is expired or missing an expiry date.",
    ),
    "STAT_DEC_NAME_PRESENT": (
        "fail",
        "We couldn’t find the declarant’s name on the statutory declaration.",
    ),
    "STAT_DEC_DATE_PRESENT": (
        "warn",
        "We couldn’t find the declaration date. Please confirm when it was signed.",
    ),
    "STAT_DEC_PROVIDER_REVIEW": (
        "info",
        "Statutory declaration received — confirm it is required (pending check and/or overseas residency) and covers the right offences.",
    ),
    "FIRST_AID_UNIT": (
        "warn",
        "We couldn’t confirm a standard first-aid unit code. Please verify the units on the certificate.",
    ),
    "CPR_CURRENCY": (
        "warn",
        "A CPR-related unit wasn’t clearly found. Please check the certificate.",
    ),
    "WWCC_FORMAT": (
        "warn",
        "The Working with Children number format looks unexpected for the state shown. Please verify it.",
    ),
    "VISA_STATUS": (
        "warn",
        "Visa status wasn’t clear from the document. Please review work rights carefully.",
    ),
    "INSURANCE_COVERS_TODAY": (
        "fail",
        "This insurance period doesn’t appear to cover today. Please upload a current certificate of currency.",
    ),
    "PASSPORT_NUMBER_PRESENT": (
        "fail",
        "We couldn’t find a passport number on this document.",
    ),
    "REGO_PRESENT": (
        "fail",
        "We couldn’t find the vehicle registration number.",
    ),
    "DOWNLOAD_FAILED": (
        "fail",
        "We couldn’t download the file. Please try uploading again.",
    ),
    "SSRF_BLOCKED": (
        "fail",
        "That file URL isn’t allowed. Please upload via the supported file host.",
    ),
    "UNSUPPORTED_MEDIA": (
        "fail",
        "This file format isn’t supported. Please upload a PDF or image (PNG/JPG).",
    ),
    "FILE_TOO_LARGE": (
        "fail",
        "This file is too large. Please upload a smaller PDF or image.",
    ),
}

# Mid-band name scores often reflect titles / middle names; near-zero means different people.
_NAME_MISMATCH_DIFFERENT = (
    "These names look different. Confirm the correct worker is selected, "
    "or correct the extracted name."
)
_NAME_MISMATCH_NEAR = (
    "Titles like Mr/Mrs or middle names can lower the match score — "
    "confirm these are the same person."
)
_NAME_MATCH_NEAR_THRESHOLD = 0.55
_NAME_MATCH_DIFFERENT_CEILING = 0.2


def name_mismatch_user_message(score: float | None) -> str:
    """Score-aware copy for NAME_MISMATCH (and failed NAME_MATCHES_WORKER)."""
    if score is not None and score < _NAME_MATCH_DIFFERENT_CEILING:
        return _NAME_MISMATCH_DIFFERENT
    if score is not None and score < _NAME_MATCH_NEAR_THRESHOLD:
        return _NAME_MISMATCH_NEAR
    return _CATALOG["NAME_MISMATCH"][1]


_STATUS_MESSAGES: dict[str, str] = {
    "completed": "Document processed successfully.",
    "needs_review": "We need you to review this document before it can be confirmed.",
    "failed": "We couldn’t process this document. Please try again with a clearer file.",
}


def user_message_for(
    code: str,
    *,
    fallback: str | None = None,
    passed: bool | None = None,
) -> str:
    if passed is True and code in _PASS_OK_CODES:
        return "Looks good."
    entry = _CATALOG.get(code)
    if entry is None:
        return fallback or _generic_fallback(code)
    return entry[1]


def severity_for(code: str, *, default: Severity = "warn") -> Severity:
    entry = _CATALOG.get(code)
    if entry is None:
        return default
    return entry[0]


def enrich_warning(item: WarningItem) -> WarningItem:
    data = item.model_dump()
    if not data.get("user_message"):
        data["user_message"] = user_message_for(
            item.code, fallback=item.message or item.code
        )
    if not data.get("severity"):
        data["severity"] = severity_for(item.code)
    return WarningItem.model_validate(data)


def enrich_compliance_check(check: ComplianceCheck) -> ComplianceCheck:
    data = check.model_dump()
    if not data.get("user_message"):
        data["user_message"] = user_message_for(
            check.code,
            fallback=check.message,
            passed=check.passed,
        )
    if not check.passed:
        data["severity"] = severity_for(check.code, default=check.severity)
    return ComplianceCheck.model_validate(data)


def build_issues(
    *,
    warnings: list[WarningItem],
    compliance: ComplianceBlock | None,
    extraction_status: str,
) -> list[UserFacingIssue]:
    issues: list[UserFacingIssue] = []
    seen: set[tuple[str, str | None, str]] = set()

    # Meta / telemetry — keep on warnings[] for debug, hide from UI issues[].
    _ISSUES_SKIP = {
        "CACHE_HIT",
        "TEXT_SOURCE",
        "PAGES",
        "LOCAL_LLM_CANDIDATE",
        "LOCAL_GAPFILL",
    }

    for warning in warnings:
        enriched = enrich_warning(warning)
        if enriched.code in _ISSUES_SKIP:
            continue
        key = (enriched.code, enriched.field, "warning")
        if key in seen:
            continue
        seen.add(key)
        issues.append(
            UserFacingIssue(
                code=enriched.code,
                severity=enriched.severity or severity_for(enriched.code),
                field=enriched.field,
                message=enriched.message,
                user_message=enriched.user_message or enriched.message,
                source="warning",
            )
        )

    if compliance is not None:
        for check in compliance.checks:
            # Surface failures and soft warnings (e.g. expiring soon).
            show = (not check.passed) or (
                check.severity == "warn"
                and (check.code.endswith("SOON") or not check.passed)
            )
            if not show:
                continue
            enriched = enrich_compliance_check(check)
            key = (enriched.code, enriched.field, "compliance")
            if key in seen:
                continue
            seen.add(key)
            issues.append(
                UserFacingIssue(
                    code=enriched.code,
                    severity=enriched.severity,
                    field=enriched.field,
                    message=enriched.message,
                    user_message=enriched.user_message or enriched.message,
                    source="compliance",
                )
            )

    if extraction_status in {"needs_review", "failed"} and not any(
        i.severity in {"warn", "fail"} for i in issues
    ):
        issues.append(
            UserFacingIssue(
                code=f"STATUS_{extraction_status.upper()}",
                severity="fail" if extraction_status == "failed" else "warn",
                field=None,
                message=extraction_status,
                user_message=_STATUS_MESSAGES.get(
                    extraction_status, "Please review this document."
                ),
                source="status",
            )
        )

    order = {"fail": 0, "warn": 1, "info": 2}
    issues.sort(key=lambda i: (order.get(i.severity, 9), i.code))
    return issues


def enrich_extraction_response(
    response: DocumentExtractionResponse,
) -> DocumentExtractionResponse:
    """Attach user_message on warnings/checks and top-level issues list."""
    score = response.name_match_score
    if score is None and response.compliance is not None:
        score = response.compliance.name_match_score

    warnings: list[WarningItem] = []
    for warning in response.warnings:
        enriched = enrich_warning(warning)
        if enriched.code == "NAME_MISMATCH" and not warning.user_message:
            enriched = enriched.model_copy(
                update={"user_message": name_mismatch_user_message(score)}
            )
        warnings.append(enriched)

    compliance = response.compliance
    if compliance is not None:
        checks: list[ComplianceCheck] = []
        for check in compliance.checks:
            enriched_check = enrich_compliance_check(check)
            if (
                enriched_check.code == "NAME_MATCHES_WORKER"
                and not check.passed
                and not check.user_message
            ):
                enriched_check = enriched_check.model_copy(
                    update={"user_message": name_mismatch_user_message(score)}
                )
            checks.append(enriched_check)
        compliance = compliance.model_copy(
            update={
                "checks": checks,
                "user_summary": _compliance_user_summary(compliance),
            }
        )
    issues = build_issues(
        warnings=warnings,
        compliance=compliance,
        extraction_status=response.extraction_status,
    )
    return response.model_copy(
        update={
            "warnings": warnings,
            "compliance": compliance,
            "issues": issues,
            "status_user_message": _STATUS_MESSAGES.get(response.extraction_status),
        }
    )


def _compliance_user_summary(block: ComplianceBlock) -> str:
    if block.overall == "pass":
        return "Screening checks look OK for this document."
    if block.overall == "fail":
        return (
            "This document failed one or more compliance checks. "
            "Please fix or replace it."
        )
    return "This document needs a manager or worker review before it can be accepted."


def _generic_fallback(code: str) -> str:
    readable = code.replace("_", " ").strip().lower()
    if not readable:
        return "Something needs your attention on this document."
    return f"Please review this issue: {readable}."
