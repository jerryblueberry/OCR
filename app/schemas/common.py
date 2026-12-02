from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl

FieldSource = Literal[
    "ocr",
    "pdf_text",
    "discovery",
    "recovery",
    "derived",
    "human_correction",
    "local_gapfill",
    "local_llm",
    "groq",
]


class ExtractedField(BaseModel):
    value: Any = None
    raw_text: str | None = None
    confidence: float | None = None
    source_page: int | None = None
    derived: bool = False
    bbox: list[float] | None = Field(
        default=None,
        description="Normalised page bbox [x0,y0,x1,y1] in 0..1, when known",
    )
    source: FieldSource | None = None


class WarningItem(BaseModel):
    code: str
    message: str
    field: str | None = None
    severity: Literal["info", "warn", "fail"] | None = Field(
        default=None,
        description="UI severity; filled when enriching the API response",
    )
    user_message: str | None = Field(
        default=None,
        description="Human-friendly copy for frontend display (no PII)",
    )


class FieldCorrectionValue(BaseModel):
    value: Any = None
    raw_text: str | None = None


class PatchDocumentFieldsRequest(BaseModel):
    fields: dict[str, FieldCorrectionValue] = Field(
        ...,
        description=(
            "Corrected field values. Keys may be snake_case (internal) or "
            "Mongo camelCase when the process ran with target_fields / host_field_mode."
        ),
    )
    reviewer_id: str | None = None


class ProcessDocumentRequest(BaseModel):
    file_url: HttpUrl = Field(..., description="Cloudinary (or other) file URL")
    external_document_id: str | None = Field(
        default=None, description="Document id from the Node/Mongo onboarding app"
    )
    worker_id: str | None = Field(
        default=None,
        description=(
            "Target worker id from the host (Mongo). For admin Extract this is the "
            "worker being reviewed — not the admin user."
        ),
    )
    mime_type: str | None = None
    file_type_hint: str | None = Field(
        default=None,
        description="Alias for mime_type (host may send file_type_hint)",
    )
    hinted_document_type: str | None = Field(
        default=None,
        description="Optional hint from Node, e.g. first_aid_certificate",
    )
    expected_document_type: str | None = Field(
        default=None,
        description="Preferred OCR slug from host cert row (alias of hinted_document_type)",
    )
    certification_type_name: str | None = Field(
        default=None,
        description="Host CertificationType.name, e.g. CPR/First Aid Certificate",
    )
    residency_status: str | None = Field(
        default=None,
        description="Citizen | NZCitizen | StudentVisa | …",
    )
    target_fields: list[str] | None = Field(
        default=None,
        description="Mongo requiredFields keys to project into response.fields",
    )
    locale: str | None = Field(default="en-AU")
    worker_registered_name: str | None = None
    worker_display_name: str | None = Field(
        default=None,
        description="Alias for worker_registered_name (compliance name match)",
    )
    force: bool = Field(
        default=False,
        description="Bypass sha256 result cache and reprocess",
    )
    model_id: str | None = Field(
        default=None,
        description="Configurable extraction model key (platform registry)",
    )
    model_version: int | None = Field(
        default=None,
        description="Specific model version; omit for latest published",
        ge=1,
    )
    workspace_id: str | None = Field(
        default="default",
        description="Tenant/workspace for model resolution",
    )
    compliance_profile: str | None = Field(
        default="aged_care",
        description="Compliance rule pack: aged_care (default) | generic",
    )
    provider_program: str | None = Field(
        default=None,
        description=(
            "Aged care program context for review messaging only: "
            "standard | chsp_natsifacp (does not auto-adjudicate offences)"
        ),
    )
    use_llm: bool = Field(
        default=False,
        description=(
            "Per-request LLM gap-fill after OCR/specialised extractors. "
            "Default false = OCR only (fast). Requires ENABLE_LOCAL_LLM=true. "
            "Default eligibility is all types (LLM_ELIGIBLE_DOCUMENT_TYPES=*). "
            "Keeps OCR values; only fills empty fields; grounded + validated."
        ),
    )
    use_llm_rag: bool | None = Field(
        default=None,
        description=(
            "Optional few-shot RAG when use_llm=true. null = use ENABLE_LLM_RAG; "
            "true/false overrides for this request."
        ),
    )
    # Optional admin observability (host proxy). Never used for name match.
    caller_role: str | None = Field(
        default=None,
        description='Optional host caller role, e.g. "admin" (logging only)',
    )
    caller_user_id: str | None = Field(
        default=None,
        description=(
            "Optional admin/user Mongo id of the host caller. Logging only — "
            "never used for NAME_MISMATCH / compliance name match."
        ),
    )

    def resolved_mime_type(self) -> str | None:
        return self.mime_type or self.file_type_hint

    def resolved_worker_name(self) -> str | None:
        return self.worker_display_name or self.worker_registered_name

    def resolved_document_type_hint(self) -> str | None:
        from app.host_contract.aliases import resolve_expected_document_type

        return resolve_expected_document_type(
            expected_document_type=self.expected_document_type,
            hinted_document_type=self.hinted_document_type,
            certification_type_name=self.certification_type_name,
        )


class CandidateType(BaseModel):
    document_type: str
    score: int
    confidence: float | None = None
    display_name: str | None = None


class FieldCorrectionRecord(BaseModel):
    field: str
    old_value: Any = None
    new_value: Any = None
    reviewer_id: str | None = None
    at: str


class ComplianceCheck(BaseModel):
    code: str
    passed: bool
    message: str
    field: str | None = None
    severity: Literal["info", "warn", "fail"] = "warn"
    user_message: str | None = Field(
        default=None,
        description="Human-friendly copy for frontend display (no PII)",
    )


class ComplianceBlock(BaseModel):
    is_expired: bool | None = None
    days_to_expiry: int | None = None
    name_matches_worker: bool | None = None
    name_match_score: float | None = None
    checks: list[ComplianceCheck] = Field(default_factory=list)
    overall: Literal["pass", "review", "fail"] = "review"
    matched_variant: str | None = None
    user_summary: str | None = Field(
        default=None,
        description="Short overall compliance summary for UI banners",
    )


class DocumentSegment(BaseModel):
    document_type: str
    page_numbers: list[int] = Field(default_factory=list)
    classification_confidence: float | None = None


class BarcodePayload(BaseModel):
    value: str
    symbology: str
    bbox: list[float] | None = None
    source_page: int | None = None


class FieldCandidate(BaseModel):
    value: Any = None
    raw_text: str | None = None
    confidence: float | None = None
    label: str | None = None
    bbox: list[float] | None = None
    page: int | None = None


class UserFacingIssue(BaseModel):
    """Unified validation/compliance issue for frontend banners and field callouts."""

    code: str
    severity: Literal["info", "warn", "fail"] = "warn"
    field: str | None = None
    message: str = Field(description="Technical / debug message")
    user_message: str = Field(description="Human-readable copy for UI (no PII)")
    source: Literal["warning", "compliance", "status"] = "warning"


class DocumentExtractionResponse(BaseModel):
    document_id: str
    external_document_id: str | None = None
    document_type: str
    document_title_detected: str | None = None
    classification_confidence: float | None = None
    extraction_status: Literal["completed", "needs_review", "failed"]
    status_user_message: str | None = Field(
        default=None,
        description="Short user-facing summary of extraction_status for UI",
    )
    fields: dict[str, ExtractedField]
    warnings: list[WarningItem] = Field(default_factory=list)
    issues: list[UserFacingIssue] = Field(
        default_factory=list,
        description=(
            "Deduped actionable issues (warnings + failed compliance) with "
            "user_message for frontend display"
        ),
    )
    file_url: str | None = None
    name_match_score: float | None = None
    cache_hit: bool = False
    top_candidate_types: list[CandidateType] = Field(default_factory=list)
    extras: dict[str, Any] = Field(
        default_factory=dict,
        description="Discovery payload: dates/roles, names, id tokens, contacts",
    )
    corrections: list[FieldCorrectionRecord] = Field(
        default_factory=list,
        description="Human field corrections (feedback loop / eval labels)",
    )
    compliance: ComplianceBlock | None = None
    document_segments: list[DocumentSegment] = Field(default_factory=list)
    barcodes: list[BarcodePayload] = Field(default_factory=list)
    matched_variant: str | None = None
    residency_status: str | None = None
    certification_type_name: str | None = None
    host_field_mode: bool = Field(
        default=False,
        description="True when fields keys are Mongo target_fields (camelCase)",
    )
    extraction_model: str | None = Field(
        default=None,
        description="Configurable model key used for extraction",
    )
    extraction_model_version: int | None = None
    ocr_engine: str | None = None
    ranker_version: str | None = None
    field_candidates: dict[str, list[FieldCandidate]] = Field(
        default_factory=dict,
        description="Alternative candidates per field for review UI",
    )
    pipeline_version: str | None = None
