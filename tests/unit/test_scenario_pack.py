"""Wide-range scenario pack: new issuer/layout/country fixtures must extract cleanly."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

SCENARIOS = [
    "drivers_licence/sample_qld_01.json",
    "drivers_licence/sample_wa_01.json",
    "drivers_licence/sample_sa_01.json",
    "drivers_licence/sample_act_01.json",
    "drivers_licence/sample_tas_01.json",
    "drivers_licence/sample_nt_01.json",
    "drivers_licence/sample_kenya_noisy_01.json",
    "drivers_licence/sample_uk_01.json",
    "drivers_licence/sample_vic_01.json",
    "insurance_policy/sample_03.json",
    "insurance_policy/sample_04.json",
    "insurance_policy/sample_youi_01.json",
    "insurance_policy/sample_budget_01.json",
    "insurance_policy/sample_gio_01.json",
    "insurance_policy/sample_rac_01.json",
    "liability_insurance/sample_03.json",
    "liability_insurance/sample_04.json",
    "liability_insurance/sample_cgu_01.json",
    "liability_insurance/sample_hdi_01.json",
    "liability_insurance/sample_qbe_01.json",
    "wwcc/sample_02.json",
    "wwcc/sample_nsw_01.json",
    "wwcc/sample_qld_01.json",
    "wwcc/sample_tas_01.json",
    "wwcc/sample_act_01.json",
    "wwcc/sample_nt_01.json",
    "police_check/sample_afp_01.json",
    "police_check/sample_wa_01.json",
    "police_check/sample_nsw_01.json",
    "police_check/sample_vic_01.json",
    "ndis_worker_screening/sample_qld_01.json",
    "ndis_worker_screening/sample_vic_01.json",
    "ndis_worker_screening/sample_sa_01.json",
    "ndis_worker_screening/sample_nsw_01.json",
    "ndis_orientation_certificate/sample_03.json",
    "ndis_orientation_certificate/sample_04.json",
    "ndis_orientation_certificate/sample_comm_01.json",
    "passport/sample_au_02.json",
    "passport/sample_kenya_01.json",
    "passport/sample_nz_01.json",
    "passport/sample_uk_01.json",
    "visa_grant/sample_482_01.json",
    "visa_grant/sample_485_01.json",
    "visa_grant/sample_189_01.json",
    "vevo/sample_02.json",
    "vevo/sample_500_01.json",
    "vevo/sample_482_01.json",
    "vehicle_registration/sample_nsw_01.json",
    "vehicle_registration/sample_vic_01.json",
    "vehicle_registration/sample_qld_01.json",
    "vehicle_registration/sample_wa_01.json",
    "vaccination/sample_02.json",
    "vaccination/sample_covid_booster_01.json",
    "vaccination/sample_flu_01.json",
    "qualification_certificate/sample_cert_iv_01.json",
    "qualification_certificate/sample_diploma_01.json",
    "qualification_certificate/sample_bachelor_01.json",
    "qualification_certificate/sample_cert_iii_01.json",
    "training_certificate/sample_meds_01.json",
    "training_certificate/sample_mhfa_01.json",
    "training_certificate/sample_food_01.json",
    "training_certificate/sample_hand_hygiene_01.json",
    "training_certificate/sample_infection_noisy_01.json",
    "first_aid_certificate/sample_02.json",
    "first_aid_certificate/sample_childcare_01.json",
    "first_aid_certificate/sample_cpr_only_01.json",
    "first_aid_certificate/sample_glued_01.json",
    "first_aid_certificate/sample_hltaid011_01.json",
]


@pytest.mark.parametrize("rel", SCENARIOS)
def test_scenario_matches_expected(rel: str):
    clear_registry_cache()
    sample_path = FIXTURES / rel
    expected_path = sample_path.with_name(
        sample_path.name.replace(".json", ".expected.json")
    )
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    doc_type = expected["document_type"]
    fields, warnings, status, _extras = extract_for_type(
        doc_type, sample["text"], source_page=1
    )
    assert status in {"completed", "needs_review"}
    for key, value in expected["fields"].items():
        assert fields[key].value == value, f"{rel} {key}: {fields[key].value!r} != {value!r}"
    blocking = [
        w
        for w in warnings
        if w.code in {"FIELD_INVALID"} and w.field in expected["fields"]
    ]
    assert not blocking
