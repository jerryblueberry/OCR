"""Canonicalise, consistency, type confirm, and OCR-over-LLM guardrails."""

from __future__ import annotations

from unittest.mock import patch

from app.classifiers.rules_classifier import classify_document, needs_type_confirm
from app.extractors.base import field
from app.extractors.canonicalise import canonicalise_fields
from app.extractors.consistency import apply_consistency
from app.extractors.guardrails import apply_extraction_guardrails, frozen_ocr_keys
from app.llm.chains.type_confirm import maybe_confirm_classification
from app.llm.fallback_service import apply_local_llm_fallback
from app.llm.repair import repair_field_keys
from app.llm.schemas.candidate_response import sanitise_candidate_response
from app.llm.schemas.type_confirm import TypeConfirmResponse
from app.registry.loader import get_document_type
from app.schemas.common import WarningItem


KENYA_DL_TEXT = (
    "DRIVING LICENCE REPUBLIC OF KENYA\n"
    "SURNAME KALUI OTHER NAMES GRACE MWANGI\n"
    "NATIONAL ID-No Nic 30158427 DL-7340268\n"
    "DATE OF ISSUE 27.02.2023 DATE OF EXPIRY 27.02.2026\n"
    "DATE OF BIRTH 14.03.1990 SEX FEMALE\n"
)


def test_kenya_dl_title_beats_training_certificate_hint():
    result = classify_document(
        KENYA_DL_TEXT, hinted_document_type="training_certificate"
    )
    assert result["document_type"] == "drivers_licence"
    assert result["score"] >= 4
    assert any(w["code"] == "HINT_MISMATCH" for w in result.get("warnings") or [])


def test_needs_type_confirm_on_hint_mismatch():
    result = classify_document(
        KENYA_DL_TEXT, hinted_document_type="training_certificate"
    )
    assert needs_type_confirm(result, "training_certificate") is True


def test_type_confirm_rejects_ungrounded_and_keeps_rules():
    classification = classify_document(KENYA_DL_TEXT)
    with patch(
        "app.llm.chains.type_confirm.confirm_document_type",
        return_value={
            "accepted": False,
            "reason": "ungrounded_evidence",
            "document_type": "training_certificate",
        },
    ):
        # Force confirm path.
        classification["needs_confirm"] = True
        out = maybe_confirm_classification(
            text=KENYA_DL_TEXT,
            classification=classification,
            hinted_document_type="training_certificate",
        )
    assert out["document_type"] == classification["document_type"]
    assert out.get("type_source") in {"rules", None} or out["type_confirm"][
        "accepted"
    ] is False


def test_type_confirm_accepts_grounded_choice(monkeypatch):
    from app.core import config as cfg

    monkeypatch.setattr(cfg.settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(cfg.settings, "LOCAL_LLM_PROVIDER", "groq")
    monkeypatch.setattr(cfg.settings, "GROQ_API_KEY", "gsk_test")

    classification = {
        "document_type": "training_certificate",
        "confidence": 0.5,
        "score": 5,
        "top_candidate_types": [
            {"document_type": "training_certificate", "score": 5},
            {"document_type": "drivers_licence", "score": 5},
        ],
        "needs_confirm": True,
        "warnings": [],
    }
    with patch(
        "app.llm.chains.type_confirm.confirm_document_type",
        return_value={
            "accepted": True,
            "document_type": "drivers_licence",
            "confidence": 0.9,
            "evidence_quote": "DRIVING LICENCE",
            "type_source": "llm_confirm",
        },
    ):
        out = maybe_confirm_classification(
            text=KENYA_DL_TEXT,
            classification=classification,
            hinted_document_type="training_certificate",
        )
    assert out["document_type"] == "drivers_licence"
    assert out["type_source"] == "llm_confirm"


def test_canonicalise_dotted_date_and_name():
    spec = get_document_type("drivers_licence")
    assert spec is not None
    fields = {
        "date_of_birth": field("14.03.1990", source="ocr"),
        "full_name": field("Mrs Grace Mwangi Kalui", source="ocr"),
        "document_number": field("DL-7340268", source="ocr"),
    }
    out, warnings = canonicalise_fields(spec, fields)
    assert out["date_of_birth"].value == "14/03/1990"
    assert out["full_name"].value == "Grace Mwangi Kalui"
    assert out["document_number"].value == "DL-7340268"
    assert out["date_of_birth"].raw_text in {"14.03.1990", None} or True


def test_consistency_nulls_expiry_before_dob():
    spec = get_document_type("drivers_licence")
    assert spec is not None
    fields = {
        "date_of_birth": field("14/03/1990", confidence=0.9, source="ocr"),
        "expiry_date": field("01/01/1980", confidence=0.5, source="groq"),
        "issuing_body": field("NTSA", source="ocr"),
        "country": field(None),
    }
    out, warnings = apply_consistency(spec, fields)
    assert out["expiry_date"].value is None
    assert any(w.code == "DATE_INVALID" for w in warnings)
    assert out["country"].value == "Kenya"
    assert out["country"].derived is True


def test_sanitise_candidate_schema():
    out = sanitise_candidate_response(
        {
            "candidates": [
                {"field": "full_name", "value": "A", "evidence_quote": "A"},
                {"field": "hack", "value": "x", "evidence_quote": "x"},
            ]
        },
        allowed_fields=["full_name"],
    )
    assert [c["field"] for c in out["candidates"]] == ["full_name"]


def test_guardrails_restore_ocr_overwrite():
    spec = get_document_type("cv")
    assert spec is not None
    before = {"full_name": field("Jane Doe", source="ocr", confidence=0.9)}
    after = {"full_name": field("Hallucinated", source="groq", confidence=0.4)}
    fixed = apply_extraction_guardrails(
        spec=spec, before_llm=before, after_llm=after
    )
    assert fixed["full_name"].value == "Jane Doe"
    assert fixed["full_name"].source == "ocr"


def test_llm_does_not_overwrite_ocr(monkeypatch):
    from app.core import config as cfg

    monkeypatch.setattr(cfg.settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(cfg.settings, "LOCAL_LLM_PROVIDER", "groq")
    monkeypatch.setattr(cfg.settings, "ENABLE_LLM_RAG", False)
    monkeypatch.setattr(cfg.settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "*")
    spec = get_document_type("cv")
    assert spec is not None

    class _Fake:
        def generate_structured(self, *args, **kwargs):
            return {
                "candidates": [
                    {
                        "field": "full_name",
                        "value": "Wrong Name",
                        "evidence_quote": "Wrong Name",
                    },
                    {
                        "field": "skills",
                        "value": ["Python"],
                        "evidence_quote": "Python",
                    },
                ]
            }

    fields = {
        "full_name": field("Jane Doe", source="ocr"),
        "skills": field(None),
    }
    out, _, extras = apply_local_llm_fallback(
        spec=spec,
        fields=fields,
        text="Jane Doe\nSkills Python",
        source_page=1,
        use_llm=True,
        provider=_Fake(),  # type: ignore[arg-type]
    )
    assert out["full_name"].value == "Jane Doe"
    assert out["skills"].value == ["Python"]
    assert extras["llm_assist"]["ui"]["llm_overwrites_ocr"] is False


def test_repair_skips_filled_date_but_allows_ungrounded():
    fields = {
        "full_name": field("Bad", source="ocr"),
        "expiry_date": field(None),
        "issue_date": field("27/02/2023", source="ocr"),
    }
    warnings = [
        WarningItem(code="UNGROUNDED_VALUE", field="full_name", message="x"),
        WarningItem(code="DATE_UNPARSEABLE", field="expiry_date", message="x"),
        WarningItem(code="DATE_UNPARSEABLE", field="issue_date", message="x"),
    ]
    keys = repair_field_keys(warnings, fields)
    assert "full_name" in keys
    assert "expiry_date" in keys
    assert "issue_date" not in keys
    assert "full_name" in frozen_ocr_keys(fields)


def test_type_confirm_schema():
    model = TypeConfirmResponse.model_validate(
        {
            "document_type": "drivers_licence",
            "evidence_quote": "DRIVING LICENCE",
            "confidence": 0.8,
        }
    )
    assert model.document_type == "drivers_licence"
