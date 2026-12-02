#!/usr/bin/env python3
"""Generate / refresh expected JSON for synthetic OCR scenario fixtures.

Better intelligence on this stack (no LLM on the 4GB VPS) comes from:
  1. Diverse synthetic scenarios (layout / issuer / country variants)
  2. Specialised parsers + country profiles / YAML variants
  3. LightGBM candidate ranker trained on fixtures + corrections

Usage (from repo root):
  python scripts/generate_scenario_fixtures.py
  python scripts/generate_scenario_fixtures.py --only drivers_licence
  python -m app.eval
  python scripts/seed_synthetic_corrections.py
  python scripts/train_candidate_ranker.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.extractors.dispatch import extract_for_type  # noqa: E402
from app.registry.loader import clear_registry_cache  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"

KEEP_FIELDS: dict[str, list[str]] = {
    "drivers_licence": [
        "full_name",
        "date_of_birth",
        "document_number",
        "licence_class",
        "issue_date",
        "expiry_date",
        "country",
        "state_or_territory",
        "county_or_region",
        "conditions",
        "issuing_body",
        "national_id_number",
        "blood_group",
        "gender",
    ],
    "insurance_policy": [
        "full_name",
        "policy_number",
        "cover_type",
        "issue_date",
        "expiry_date",
        "vehicle_registration",
        "vehicle_year",
        "vehicle_description",
        "vehicle_usage",
        "liability_limit",
        "basic_excess",
        "total_premium",
        "issuing_body",
        "state_or_territory",
        "country",
    ],
    "liability_insurance": [
        "full_name",
        "policy_number",
        "cover_type",
        "liability_limit",
        "issue_date",
        "expiry_date",
        "issuing_body",
        "country",
    ],
    "wwcc": [
        "full_name",
        "document_number",
        "date_of_birth",
        "issue_date",
        "expiry_date",
        "state_or_territory",
        "outcome",
        "issuing_body",
    ],
    "first_aid_certificate": [
        "full_name",
        "unit_codes",
        "issue_date",
        "issuing_body",
        "certificate_number",
        "rto_code",
        "course_title",
    ],
    "police_check": [
        "full_name",
        "date_of_birth",
        "document_number",
        "afp_reference",
        "issue_date",
        "as_at_date",
        "result",
        "issuing_body",
        "state_or_territory",
    ],
    "ndis_worker_screening": [
        "full_name",
        "date_of_birth",
        "worker_screening_id",
        "document_number",
        "issue_date",
        "expiry_date",
        "status",
        "state_or_territory",
        "issuing_body",
    ],
    "ndis_orientation_certificate": [
        "full_name",
        "completion_date",
        "issue_date",
        "certificate_number",
        "document_number",
        "module_name",
        "issuing_body",
    ],
    "passport": [
        "full_name",
        "passport_number",
        "document_number",
        "nationality",
        "country",
        "date_of_birth",
        "issue_date",
        "expiry_date",
        "sex",
    ],
    "visa_grant": [
        "full_name",
        "date_of_birth",
        "visa_subclass",
        "visa_grant_number",
        "document_number",
        "grant_date",
        "expiry_date",
        "passport_number",
        "passport_country",
        "application_id",
        "visa_conditions",
    ],
    "vevo": [
        "full_name",
        "date_of_birth",
        "visa_subclass",
        "visa_grant_number",
        "document_number",
        "expiry_date",
        "visa_status",
        "work_entitlements",
    ],
    "vehicle_registration": [
        "full_name",
        "vehicle_registration",
        "document_number",
        "expiry_date",
        "vehicle_description",
        "state_or_territory",
        "country",
    ],
    "vaccination": [
        "full_name",
        "date_of_birth",
        "vaccine_name",
        "dose_number",
        "vaccination_date",
        "issuing_body",
    ],
    "qualification_certificate": [
        "full_name",
        "qualification_title",
        "degree_level",
        "qualification_code",
        "certificate_number",
        "issue_date",
        "issuing_body",
        "rto_code",
    ],
    "training_certificate": [
        "full_name",
        "qualification_title",
        "course_title",
        "certificate_number",
        "document_number",
        "issue_date",
        "completion_date",
        "expiry_date",
        "issuing_body",
    ],
    "cv": [
        "full_name",
        "email",
        "phone",
        "location",
        "skills",
        "languages",
        "country",
        "availability",
    ],
}


def _iter_samples(only: str | None) -> list[Path]:
    out: list[Path] = []
    for type_dir in sorted(FIXTURES.iterdir()):
        if not type_dir.is_dir() or type_dir.name.startswith(("_", "packs")):
            continue
        if only and type_dir.name != only:
            continue
        for sample in sorted(type_dir.glob("*.json")):
            if sample.name.endswith(".expected.json"):
                continue
            out.append(sample)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        help="Limit to one document_type folder (e.g. drivers_licence)",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Overwrite *.expected.json from current extractor output",
    )
    args = parser.parse_args(argv)

    clear_registry_cache()
    samples = _iter_samples(args.only)
    if not samples:
        print("No fixtures found.", file=sys.stderr)
        return 1

    ok = 0
    for sample_path in samples:
        sample = json.loads(sample_path.read_text(encoding="utf-8"))
        doc_type = sample.get("hinted_document_type") or sample_path.parent.name
        fields, warnings, status, extras = extract_for_type(
            doc_type, sample["text"], source_page=1
        )
        keep = KEEP_FIELDS.get(doc_type, [])
        extracted = {
            key: fields[key].value
            for key in keep
            if fields.get(key) is not None and fields[key].value is not None
        }
        blocking = [
            w
            for w in warnings
            if w.code in {"FIELD_MISSING", "FIELD_INVALID", "UNGROUNDED_VALUE"}
        ]
        print(
            f"{sample_path.relative_to(ROOT)} status={status} "
            f"variant={extras.get('matched_variant')} fields={len(extracted)} "
            f"blocking={len(blocking)}"
        )
        if args.write:
            expected = {
                "document_type": doc_type,
                "fields": extracted,
                "quality": sample.get("quality", "synthetic"),
            }
            if sample.get("meta"):
                expected["meta"] = sample["meta"]
            # Preserve CV structural mins used by unit tests.
            if doc_type == "cv":
                jobs = fields.get("work_experience")
                edu = fields.get("education")
                n_jobs = (
                    len(jobs.value)
                    if jobs is not None and isinstance(jobs.value, list)
                    else 0
                )
                n_edu = (
                    len(edu.value)
                    if edu is not None and isinstance(edu.value, list)
                    else 0
                )
                expected["work_experience_min"] = min(n_jobs, 2) if n_jobs else 0
                expected["education_min"] = min(n_edu, 2) if n_edu else 0
            exp_path = sample_path.with_name(
                sample_path.name.replace(".json", ".expected.json")
            )
            exp_path.write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
            print(f"  wrote {exp_path.name}")
        ok += 1

    print(f"Processed {ok} sample(s). Next: python -m app.eval && python scripts/train_candidate_ranker.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
