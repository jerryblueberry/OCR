"""Apply human field corrections into an extraction payload."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.host_contract.aliases import host_keys_for_internal, is_known_host_field_key
from app.schemas.common import (
    DocumentExtractionResponse,
    ExtractedField,
    FieldCorrectionRecord,
    FieldCorrectionValue,
    PatchDocumentFieldsRequest,
)


def apply_field_corrections(
    response: DocumentExtractionResponse,
    patch: PatchDocumentFieldsRequest,
) -> DocumentExtractionResponse:
    """
    Merge reviewer corrections into fields and append correction history.

    Marks corrected fields with source=human_correction and confidence=1.0.
    Sets extraction_status to completed after a successful patch.

    When host_field_mode is true, patch keys may be Mongo camelCase (preferred)
    or snake_case internals; they are resolved onto the keys stored in
    ``response.fields``.
    """
    fields = dict(response.fields)
    corrections = list(response.corrections)
    now = datetime.now(timezone.utc).isoformat()

    for raw_key, correction in patch.fields.items():
        key = resolve_patch_field_key(response, raw_key)
        old = fields.get(key)
        old_value = None if old is None else old.value
        new_field = _merge_field(old, correction)
        fields[key] = new_field
        corrections.append(
            FieldCorrectionRecord(
                field=key,
                old_value=old_value,
                new_value=new_field.value,
                reviewer_id=patch.reviewer_id,
                at=now,
            )
        )

    return response.model_copy(
        update={
            "fields": fields,
            "corrections": corrections,
            "extraction_status": "completed",
            "cache_hit": False,
        }
    )


def resolve_patch_field_key(
    response: DocumentExtractionResponse,
    patch_key: str,
) -> str:
    """
    Map a PATCH field key onto the key stored in ``response.fields``.

    Prefer exact match. In host_field_mode, also accept snake_case internals
    that map to a camelCase host key already present (or creatable) in fields.
    """
    if patch_key in response.fields:
        return patch_key

    if not response.host_field_mode:
        return patch_key

    # Snake → host camelCase via type map / defaults.
    host_key = _host_key_for_internal(
        document_type=response.document_type,
        internal_key=patch_key,
        present_keys=set(response.fields.keys()),
        target_fields=_target_fields_from_extras(response),
    )
    if host_key is not None:
        return host_key

    # Host key not yet in fields (null/missing projection) — still create it.
    if is_known_host_field_key(response.document_type, patch_key):
        return patch_key

    return patch_key


def _target_fields_from_extras(response: DocumentExtractionResponse) -> list[str]:
    extras = response.extras or {}
    raw = extras.get("target_fields")
    if isinstance(raw, list):
        return [str(x) for x in raw]
    return list(response.fields.keys())


def _host_key_for_internal(
    *,
    document_type: str,
    internal_key: str,
    present_keys: set[str],
    target_fields: list[str],
) -> str | None:
    """Find a host (camelCase) key whose source list includes ``internal_key``."""
    candidates = host_keys_for_internal(document_type, internal_key)
    if not candidates:
        return None

    for host_key in candidates:
        if host_key in present_keys:
            return host_key

    for host_key in candidates:
        if host_key in target_fields:
            return host_key

    return candidates[0]


def _merge_field(
    existing: ExtractedField | None,
    correction: FieldCorrectionValue,
) -> ExtractedField:
    base = existing.model_dump() if existing is not None else {}
    base["value"] = correction.value
    if correction.raw_text is not None:
        base["raw_text"] = correction.raw_text
    elif correction.value is not None:
        base["raw_text"] = str(correction.value)
    base["confidence"] = 1.0
    base["source"] = "human_correction"
    base["derived"] = False
    return ExtractedField.model_validate(base)


def response_from_db_payload(
    document_id: str,
    data: dict[str, Any],
) -> DocumentExtractionResponse:
    payload = {
        key: data[key]
        for key in DocumentExtractionResponse.model_fields
        if key in data
    }
    payload["document_id"] = document_id
    if "extraction_status" not in payload:
        payload["extraction_status"] = "needs_review"
    if "fields" not in payload:
        payload["fields"] = {}
    if "document_type" not in payload:
        payload["document_type"] = data.get("document_type") or "unknown"
    return DocumentExtractionResponse.model_validate(payload)
