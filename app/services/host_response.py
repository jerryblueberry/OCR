"""Apply host projection to any DocumentExtractionResponse (fresh or cached)."""

from __future__ import annotations

from app.host_contract.projection import project_fields_for_host
from app.schemas.common import DocumentExtractionResponse


def apply_host_projection(
    response: DocumentExtractionResponse,
    *,
    target_fields: list[str] | None,
    residency_status: str | None = None,
    certification_type_name: str | None = None,
) -> DocumentExtractionResponse:
    """
    If target_fields is set, rewrite response.fields to Mongo keys.

    Uses extras.fields_internal when already projected once; otherwise treats
    current fields as OCR-internal snake_case.
    """
    if not target_fields:
        return response.model_copy(
            update={
                "residency_status": residency_status or response.residency_status,
                "certification_type_name": (
                    certification_type_name or response.certification_type_name
                ),
                "host_field_mode": False,
            }
        )

    extras = dict(response.extras or {})
    internal_raw = extras.get("fields_internal")
    if isinstance(internal_raw, dict) and internal_raw:
        from app.schemas.common import ExtractedField

        internal = {
            k: ExtractedField.model_validate(v) for k, v in internal_raw.items()
        }
    elif response.host_field_mode:
        # Already host keys without internal copy — cannot re-project safely.
        return response.model_copy(
            update={
                "residency_status": residency_status or response.residency_status,
                "certification_type_name": (
                    certification_type_name or response.certification_type_name
                ),
            }
        )
    else:
        internal = dict(response.fields)

    projected, proj_warnings, internal_copy = project_fields_for_host(
        document_type=response.document_type,
        internal_fields=internal,
        target_fields=target_fields,
    )
    extras["fields_internal"] = {
        k: v.model_dump(mode="json") for k, v in internal_copy.items()
    }
    extras["target_fields"] = list(target_fields)
    if residency_status:
        extras["residency_status"] = residency_status
    if certification_type_name:
        extras["certification_type_name"] = certification_type_name

    warnings = list(response.warnings)
    # Drop prior FIELD_MISSING for host keys then append fresh ones.
    warnings = [
        w
        for w in warnings
        if not (w.code == "FIELD_MISSING" and w.field in set(target_fields))
    ]
    warnings.extend(proj_warnings)

    status = response.extraction_status
    if any(w.code == "FIELD_MISSING" for w in proj_warnings):
        status = "needs_review"

    return response.model_copy(
        update={
            "fields": projected,
            "warnings": warnings,
            "extras": extras,
            "extraction_status": status,
            "residency_status": residency_status or response.residency_status,
            "certification_type_name": (
                certification_type_name or response.certification_type_name
            ),
            "host_field_mode": True,
            "cache_hit": response.cache_hit,
        }
    )
