"""CLI: python -m app.dataset validate|stats|ingest|split|verify-status"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.dataset.ingest import ingest_folder
from app.dataset.paths import resolve_training_root
from app.dataset.split import run_split, validate_no_group_leakage, load_manifest
from app.dataset.stats import collect_stats
from app.dataset.validate import validate_training_root
from app.dataset.verify import count_verified_by_type, verify_document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AecusCare dataset tools")
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="training_data root (default: repo training_data/)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("validate", help="Validate schemas + referential integrity")
    sub.add_parser("stats", help="Print counts by type/issuer/status")

    ingest_p = sub.add_parser("ingest", help="Ingest a folder of PDFs/images")
    ingest_p.add_argument("--input", type=Path, required=True)
    ingest_p.add_argument("--type", dest="document_type", required=True)
    ingest_p.add_argument("--variant", required=True)
    ingest_p.add_argument(
        "--source-kind",
        required=True,
        choices=[
            "official_specimen",
            "team_made",
            "consented_worker",
            "partner",
            "synthetic",
        ],
    )
    ingest_p.add_argument("--source-ref", required=True)
    ingest_p.add_argument("--licence-or-consent-id", required=True)
    ingest_p.add_argument("--country", default=None)
    ingest_p.add_argument("--issuer", default=None)
    ingest_p.add_argument(
        "--contains-real-pii",
        action="store_true",
        help="Mark documents as containing real PII",
    )
    ingest_p.add_argument(
        "--synthetic",
        action="store_true",
        help="Mark ingested docs as synthetic",
    )
    ingest_p.add_argument(
        "--capture-origin",
        default="digital",
        choices=["digital", "scan", "phone_photo", "synthetic"],
    )
    ingest_p.add_argument(
        "--condition",
        action="append",
        default=None,
        help="Capture condition (repeatable); default clean",
    )

    split_p = sub.add_parser(
        "split",
        help="Assign train/validation/test by issuer+variant+parent group",
    )
    split_p.add_argument("--train", type=float, default=0.7)
    split_p.add_argument("--validation", type=float, default=0.15)
    split_p.add_argument("--test", type=float, default=0.15)
    split_p.add_argument("--seed", type=int, default=42)
    split_p.add_argument(
        "--challenge-fraction",
        type=float,
        default=0.0,
        help="Fraction of groups reserved as challenge holdout",
    )

    verify_p = sub.add_parser(
        "verify-status",
        help="Mark a document draft/verified/disputed and sync manifest",
    )
    verify_p.add_argument("--doc-id", required=True)
    verify_p.add_argument(
        "--status",
        required=True,
        choices=["draft", "verified", "disputed"],
    )
    verify_p.add_argument("--annotator", default=None)
    verify_p.add_argument("--reviewer", default=None)

    check_p = sub.add_parser(
        "check-leakage",
        help="Validate current manifest has no group leakage across splits",
    )

    args = parser.parse_args(argv)
    root = resolve_training_root(args.root)

    if args.command == "validate":
        report = validate_training_root(root)
        print(
            json.dumps(
                {
                    "ok": report.ok,
                    "checked_docs": report.checked_docs,
                    "checked_manifest": report.checked_manifest,
                    "errors": report.errors,
                    "warnings": report.warnings,
                },
                indent=2,
            )
        )
        return 0 if report.ok else 1

    if args.command == "stats":
        stats = collect_stats(root)
        stats["verified_by_type"] = count_verified_by_type(root)
        print(json.dumps(stats, indent=2))
        return 0

    if args.command == "ingest":
        if not args.input.is_dir():
            print(json.dumps({"ok": False, "error": "input_not_dir"}), file=sys.stderr)
            return 2
        result = ingest_folder(
            input_dir=args.input,
            document_type=args.document_type,
            variant=args.variant,
            source_kind=args.source_kind,
            source_ref=args.source_ref,
            licence_or_consent_id=args.licence_or_consent_id,
            training_root=root,
            country=args.country,
            issuer=args.issuer,
            contains_real_pii=args.contains_real_pii,
            synthetic=args.synthetic or args.source_kind == "synthetic",
            capture_origin=args.capture_origin,
            capture_conditions=args.condition or ["clean"],
        )
        print(
            json.dumps(
                {
                    "ok": result.ingested > 0 and not result.errors,
                    "ingested": result.ingested,
                    "skipped_dupes": result.skipped_dupes,
                    "skipped_unsupported": result.skipped_unsupported,
                    "error_count": len(result.errors),
                    "error_kinds": result.errors,
                },
                indent=2,
            )
        )
        return 0 if not result.errors else 1

    if args.command == "split":
        report = run_split(
            root,
            train=args.train,
            validation=args.validation,
            test=args.test,
            seed=args.seed,
            challenge_fraction=args.challenge_fraction,
        )
        print(
            json.dumps(
                {
                    "ok": report.ok,
                    "groups": report.groups,
                    "train": report.train,
                    "validation": report.validation,
                    "test": report.test,
                    "challenge": report.challenge,
                    "leakage": report.leakage,
                    "warnings": report.warnings,
                },
                indent=2,
            )
        )
        return 0 if report.ok else 1

    if args.command == "verify-status":
        result = verify_document(
            doc_id=args.doc_id,
            status=args.status,
            annotator=args.annotator,
            reviewer=args.reviewer,
            training_root=root,
        )
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1

    if args.command == "check-leakage":
        entries = load_manifest(root)
        leakage = validate_no_group_leakage(entries)
        print(json.dumps({"ok": not leakage, "leakage": leakage, "n": len(entries)}, indent=2))
        return 0 if not leakage else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
