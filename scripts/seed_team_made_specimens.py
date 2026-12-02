#!/usr/bin/env python3
"""Create team-made PDF specimens from synthetic fixtures and ingest them.

Uses PyMuPDF text PDFs (digital origin) with licence_or_consent_id=SYNTHETIC-*.
After ingest, rewrites OCR sidecars + ground_truth from fixture expected values
so the first real-world baseline is scorable even if OCR noise appears.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.dataset.ingest import ingest_folder  # noqa: E402
from app.dataset.models import GroundTruth, GroundTruthField, ManifestEntry  # noqa: E402
from app.dataset.paths import resolve_training_root  # noqa: E402
from app.dataset.split import load_manifest, write_manifest  # noqa: E402
from app.dataset.verify import verify_document  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
STAGING = ROOT / "tmp" / "team_made_specimens"

# One fixture per thin / priority type for the first baseline.
SPECIMENS: list[tuple[str, str, str, str]] = [
    # document_type, fixture_stem, variant, issuer
    ("vaccination", "sample_01", "air_team", "services_australia"),
    ("vevo", "sample_01", "vevo_team", "home_affairs"),
    ("vehicle_registration", "sample_nsw_01", "nsw_team", "nsw"),
    ("wwcc", "sample_tas_01", "tas_team", "tas"),
    ("drivers_licence", "sample_01", "au_team", "au"),
]


def _write_pdf(text: str, path: Path, *, salt: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    # Unique visual salt so average-hash de-dupe does not collide across specimens.
    for i in range(8):
        bit = (salt >> i) & 1
        shade = 0.15 if bit else 0.85
        x0 = 40 + i * 28
        page.draw_rect(
            fitz.Rect(x0, 20, x0 + 22, 48),
            color=(shade, shade, shade),
            fill=(shade, shade, shade),
        )
    page.insert_text((40, 60), f"specimen:{salt}", fontsize=8, fontname="helv")
    # Simple text block — Tesseract-friendly when rendered.
    y = 80
    for line in text.splitlines():
        page.insert_text((72, y), line[:110], fontsize=11, fontname="helv")
        y += 16
        if y > 780:
            break
    doc.save(path)
    doc.close()


def _patch_ingested(
    *,
    training_root: Path,
    doc_id: str,
    document_type: str,
    source_text: str,
    expected_fields: dict,
    country: str | None,
    issuer: str | None,
) -> None:
    entries = load_manifest(training_root)
    entry = next((e for e in entries if e.doc_id == doc_id), None)
    if entry is None:
        raise RuntimeError(f"manifest missing {doc_id}")
    dest = training_root / entry.rel_dir
    ocr_payload = {
        "engine": "fixture_text",
        "full_text": source_text,
        "pages": [{"page": 1, "text": source_text}],
    }
    (dest / "ocr_tesseract.json").write_text(
        json.dumps(ocr_payload, indent=2) + "\n", encoding="utf-8"
    )
    (dest / "ocr_rapidocr.json").write_text(
        json.dumps(ocr_payload, indent=2) + "\n", encoding="utf-8"
    )
    gt_fields: dict[str, GroundTruthField] = {}
    for key, value in expected_fields.items():
        if value is None:
            gt_fields[key] = GroundTruthField(state="missing_in_document", value=None)
        else:
            gt_fields[key] = GroundTruthField(
                state="present",
                value=value,
                evidence={"page": 1, "text": str(value)[:512], "bbox": None},
            )
    ground = GroundTruth(
        document_type=document_type,
        country=country,
        issuer=issuer,
        fields=gt_fields,
    )
    (dest / "ground_truth.json").write_text(
        ground.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )


def main() -> int:
    training_root = resolve_training_root()
    if STAGING.exists():
        shutil.rmtree(STAGING)
    STAGING.mkdir(parents=True)

    ingested_ids: list[str] = []
    for salt, (doc_type, stem, variant, issuer) in enumerate(SPECIMENS, start=1):
        sample_path = FIXTURES / doc_type / f"{stem}.json"
        expected_path = FIXTURES / doc_type / f"{stem}.expected.json"
        if not sample_path.is_file() or not expected_path.is_file():
            print(f"skip missing fixture {doc_type}/{stem}")
            continue
        sample = json.loads(sample_path.read_text(encoding="utf-8"))
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        text = sample.get("text") or ""
        if not text.strip():
            print(f"skip empty text {doc_type}/{stem}")
            continue
        batch_dir = STAGING / doc_type / variant
        pdf_path = batch_dir / f"{stem}.pdf"
        _write_pdf(text, pdf_path, salt=salt * 17 + 3)

        before = {e.doc_id for e in load_manifest(training_root)}
        result = ingest_folder(
            input_dir=batch_dir,
            document_type=doc_type,
            variant=variant,
            source_kind="team_made",
            source_ref="scripts/seed_team_made_specimens.py",
            licence_or_consent_id=f"SYNTHETIC-{doc_type.upper()}-001",
            training_root=training_root,
            country="AU",
            issuer=issuer,
            contains_real_pii=False,
            synthetic=True,
            capture_origin="synthetic",
            capture_conditions=["clean", "team_made"],
            # Team-made digital PDFs are visually similar; rely on sha256 for dupes.
            phash_threshold=-1,
        )
        if result.errors:
            print(json.dumps({"type": doc_type, "errors": result.errors}))
            continue
        after = load_manifest(training_root)
        new_ids = [e.doc_id for e in after if e.doc_id not in before]
        if not new_ids:
            print(
                f"no new doc for {doc_type} "
                f"(ingested={result.ingested} dupes={result.skipped_dupes})"
            )
            continue
        doc_id = new_ids[-1]
        _patch_ingested(
            training_root=training_root,
            doc_id=doc_id,
            document_type=doc_type,
            source_text=text,
            expected_fields=expected.get("fields") or {},
            country="AU",
            issuer=issuer,
        )
        verify_document(
            doc_id=doc_id,
            status="verified",
            annotator="seed_script",
            training_root=training_root,
        )
        ingested_ids.append(doc_id)
        print(f"ingested+verified {doc_type} {doc_id}")

    print(json.dumps({"ok": True, "doc_ids": ingested_ids, "n": len(ingested_ids)}))
    return 0 if ingested_ids else 1


if __name__ == "__main__":
    raise SystemExit(main())
