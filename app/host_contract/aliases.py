"""Host UI / CertificationType.name → OCR document_type slug."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_ALIASES_PATH = Path(__file__).resolve().parents[1] / "registry" / "document_aliases.yaml"

# Per OCR type: ordered OCR internal keys that can satisfy a host Mongo field.
# Used when projecting to target_fields.
HOST_FIELD_SOURCES: dict[str, dict[str, list[str]]] = {
    "first_aid_certificate": {
        "number": ["certificate_number", "document_number"],
        "issuer": ["issuing_body"],
        "dateOfCompletion": ["completion_date", "issue_date"],
        "issuedDate": ["issue_date", "completion_date"],
        "expiryDate": ["expiry_date"],
    },
    "wwcc": {
        "number": ["document_number"],
        "state": ["state_or_territory"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "issuer": ["issuing_body"],
    },
    "ndis_worker_screening": {
        "workerScreeningId": ["worker_screening_id", "document_number"],
        "number": ["worker_screening_id", "document_number", "application_number"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "state": ["state_or_territory"],
        "issuer": ["issuing_body"],
    },
    "ndis_orientation_certificate": {
        "number": ["certificate_number", "document_number"],
        "dateOfCompletion": ["completion_date", "issue_date"],
        "issuedDate": ["issue_date", "completion_date"],
        "expiryDate": ["expiry_date"],
        "issuer": ["issuing_body"],
    },
    "police_check": {
        "policeRefNo": ["afp_reference", "document_number", "client_reference"],
        "number": ["afp_reference", "document_number", "client_reference"],
        "issuedDate": ["issue_date", "as_at_date"],
        "expiryDate": ["expiry_date"],
        "issuer": ["issuing_body"],
        "state": ["state_or_territory"],
    },
    "statutory_declaration": {
        "number": ["document_number"],
        "issuedDate": ["declaration_date", "issue_date"],
        "dateOfCompletion": ["declaration_date", "issue_date"],
        "issuer": ["witness_name"],
    },
    "drivers_licence": {
        "licenseNo": ["document_number"],
        "number": ["document_number"],
        "state": ["state_or_territory"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "country": ["country"],
        "issuer": ["issuing_body"],
        "nationalId": ["national_id_number"],
        "licenceClass": ["licence_class"],
        "region": ["county_or_region", "state_or_territory"],
        "conditions": ["conditions"],
    },
    "qualification_certificate": {
        "degree": ["qualification_title", "degree_level", "unit_titles"],
        "number": ["certificate_number", "qualification_code", "document_number"],
        "issuer": ["issuing_body"],
        "dateOfCompletion": ["issue_date", "completion_date"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
    },
    "visa_grant": {
        "subclass": ["visa_subclass"],
        "visaConditions": ["visa_conditions"],
        "workRights": ["visa_conditions", "sector"],
        "country": ["country", "passport_country"],
        "number": ["visa_grant_number", "document_number", "application_id"],
        "expiryDate": ["expiry_date"],
        "issuedDate": ["grant_date", "issue_date"],
    },
    "vevo": {
        "subclass": ["visa_subclass"],
        "visaConditions": ["visa_conditions"],
        "workRights": ["visa_conditions"],
        "country": ["country"],
        "number": ["document_number", "visa_grant_number"],
        "expiryDate": ["expiry_date"],
        "issuedDate": ["issue_date"],
    },
    "passport": {
        "number": ["passport_number", "document_number"],
        "country": ["country", "nationality"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
    },
    "insurance_policy": {
        "number": ["policy_number", "document_number"],
        "issuer": ["issuing_body"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "insuranceType": ["cover_type"],
        "state": ["state_or_territory"],
    },
    "liability_insurance": {
        "number": ["policy_number", "document_number"],
        "issuer": ["issuing_body"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "insuranceType": ["cover_type"],
    },
    "vehicle_registration": {
        "number": ["vehicle_registration", "document_number"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "state": ["state_or_territory"],
        "country": ["country"],
        "insuranceType": ["vehicle_description"],
    },
    "training_certificate": {
        "number": ["certificate_number", "document_number"],
        "issuer": ["issuing_body"],
        "dateOfCompletion": ["issue_date", "completion_date"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "degree": ["qualification_title"],
    },
    "vaccination": {
        "number": ["document_number"],
        "issuer": ["issuing_body"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
    },
    "unknown": {
        "number": ["document_number"],
        "issuedDate": ["issue_date"],
        "expiryDate": ["expiry_date"],
        "issuer": ["issuing_body"],
        "state": ["state_or_territory"],
        "country": ["country"],
    },
}

# Defaults when type-specific map has no entry for a host key.
_DEFAULT_SOURCES: dict[str, list[str]] = {
    "number": ["document_number", "certificate_number", "policy_number"],
    "issuedDate": ["issue_date", "grant_date", "completion_date", "as_at_date"],
    "dateOfCompletion": ["completion_date", "issue_date"],
    "expiryDate": ["expiry_date"],
    "issuer": ["issuing_body"],
    "licenseNo": ["document_number"],
    "workerScreeningId": ["worker_screening_id", "document_number"],
    "policeRefNo": ["afp_reference", "document_number", "client_reference"],
    "state": ["state_or_territory"],
    "subclass": ["visa_subclass"],
    "visaConditions": ["visa_conditions"],
    "workRights": ["visa_conditions"],
    "country": ["country", "nationality", "passport_country"],
    "degree": ["qualification_title", "degree_level"],
    "insuranceType": ["cover_type"],
}


@lru_cache(maxsize=1)
def load_document_aliases() -> dict[str, dict[str, Any]]:
    data = yaml.safe_load(_ALIASES_PATH.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def clear_alias_cache() -> None:
    load_document_aliases.cache_clear()


def resolve_document_type_from_host_name(name: str | None) -> str | None:
    """Map CertificationType.name / UI label to OCR document_type slug."""
    if not name or not name.strip():
        return None
    needle = name.strip().lower()
    aliases = load_document_aliases()
    for doc_type, meta in aliases.items():
        for host in meta.get("host_names") or []:
            if str(host).strip().lower() == needle:
                return doc_type
    # Fuzzy contains: longest host name that is contained / contains needle
    best: str | None = None
    best_len = 0
    for doc_type, meta in aliases.items():
        for host in meta.get("host_names") or []:
            h = str(host).strip().lower()
            if h in needle or needle in h:
                if len(h) > best_len:
                    best = doc_type
                    best_len = len(h)
    return best


def resolve_expected_document_type(
    *,
    expected_document_type: str | None = None,
    hinted_document_type: str | None = None,
    certification_type_name: str | None = None,
) -> str | None:
    """Prefer explicit OCR slug, then host cert name alias, then legacy hint."""
    if expected_document_type and expected_document_type.strip():
        return expected_document_type.strip()
    if hinted_document_type and hinted_document_type.strip():
        return hinted_document_type.strip()
    return resolve_document_type_from_host_name(certification_type_name)


def sources_for_host_field(document_type: str, host_key: str) -> list[str]:
    per_type = HOST_FIELD_SOURCES.get(document_type) or {}
    if host_key in per_type:
        return list(per_type[host_key])
    return list(_DEFAULT_SOURCES.get(host_key) or [])


def host_keys_for_internal(document_type: str, internal_key: str) -> list[str]:
    """Reverse of sources_for_host_field: snake_case → possible Mongo camelCase keys."""
    found: list[str] = []
    seen: set[str] = set()
    per_type = HOST_FIELD_SOURCES.get(document_type) or {}
    for mapping in (per_type, _DEFAULT_SOURCES):
        for host_key, sources in mapping.items():
            if internal_key in sources and host_key not in seen:
                seen.add(host_key)
                found.append(host_key)
    return found


def is_known_host_field_key(document_type: str, host_key: str) -> bool:
    per_type = HOST_FIELD_SOURCES.get(document_type) or {}
    return host_key in per_type or host_key in _DEFAULT_SOURCES
