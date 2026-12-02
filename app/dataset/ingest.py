"""Ingest PDFs/images into training_data/aecuscare (no PII in logs)."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import fitz
from PIL import Image

from app.classifiers.rules_classifier import classify_document
from app.core.logging import get_logger
from app.dataset.hashutil import average_phash, phash_distance, sha256_file
from app.dataset.models import (
    AnnotationInfo,
    CaptureInfo,
    DocumentMetadata,
    GroundTruth,
    GroundTruthField,
    ManifestEntry,
    SourceInfo,
)
from app.dataset.ocr_store import ocr_result_to_dict
from app.dataset.paths import document_dir, manifest_path, resolve_training_root
from app.extractors.dispatch import extract_for_type
from app.ocr.factory import get_ocr_engine
from app.ocr.pdf_text import render_pdf_page_png
from app.registry.loader import get_document_type

logger = get_logger(__name__)

SUPPORTED_SUFFIXES = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".heic",
}
PHASH_DUP_THRESHOLD = 5
RENDER_DPI = 200


@dataclass
class IngestResult:
    ingested: int = 0
    skipped_dupes: int = 0
    skipped_unsupported: int = 0
    errors: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


def discover_files(input_dir: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() in SUPPORTED_SUFFIXES:
            files.append(path)
    return files


def ingest_folder(
    *,
    input_dir: Path,
    document_type: str,
    variant: str,
    source_kind: str,
    source_ref: str,
    licence_or_consent_id: str,
    training_root: Path | None = None,
    country: str | None = None,
    issuer: str | None = None,
    contains_real_pii: bool = False,
    synthetic: bool = False,
    capture_origin: str = "digital",
    capture_conditions: list[str] | None = None,
    phash_threshold: int = PHASH_DUP_THRESHOLD,
) -> IngestResult:
    if not source_kind or not source_ref or not licence_or_consent_id:
        raise ValueError(
            "ingest requires --source-kind, --source-ref, and --licence-or-consent-id"
        )
    root = resolve_training_root(training_root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "annotations").mkdir(parents=True, exist_ok=True)

    result = IngestResult()
    existing = _load_manifest_index(root)
    files = discover_files(input_dir)
    if not files:
        result.errors.append("no supported files found")
        return result

    for path in files:
        suffix = path.suffix.lower()
        if suffix == ".heic":
            try:
                Image.open(path).load()
            except Exception:
                result.skipped_unsupported += 1
                logger.warning(
                    "dataset_ingest_skip_heic reason=unsupported_or_missing_codec"
                )
                continue
        try:
            outcome = _ingest_one(
                path=path,
                document_type=document_type,
                variant=variant,
                source_kind=source_kind,
                source_ref=source_ref,
                licence_or_consent_id=licence_or_consent_id,
                training_root=root,
                country=country,
                issuer=issuer,
                contains_real_pii=contains_real_pii,
                synthetic=synthetic,
                capture_origin=capture_origin,
                capture_conditions=capture_conditions or ["clean"],
                existing=existing,
                phash_threshold=phash_threshold,
            )
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"{path.name}:{type(exc).__name__}")
            logger.warning(
                "dataset_ingest_failed name=%s err=%s",
                path.name,
                type(exc).__name__,
            )
            continue
        if outcome == "dupe":
            result.skipped_dupes += 1
        elif outcome == "ok":
            result.ingested += 1
    return result


def _ingest_one(
    *,
    path: Path,
    document_type: str,
    variant: str,
    source_kind: str,
    source_ref: str,
    licence_or_consent_id: str,
    training_root: Path,
    country: str | None,
    issuer: str | None,
    contains_real_pii: bool,
    synthetic: bool,
    capture_origin: str,
    capture_conditions: list[str],
    existing: dict[str, ManifestEntry],
    phash_threshold: int,
) -> str:
    digest = sha256_file(path)
    if digest in existing:
        logger.info("dataset_ingest_skip_sha256 doc_present=1")
        return "dupe"

    fmt = path.suffix.lower().lstrip(".")
    if fmt == "jpeg":
        fmt = "jpg"

    doc_id = _next_doc_id(document_type, existing)
    dest = document_dir(
        training_root,
        document_type=document_type,
        variant=variant,
        doc_id=doc_id,
    )
    dest.mkdir(parents=True, exist_ok=False)
    original_path = dest / f"original.{fmt}"
    shutil.copy2(path, original_path)

    pages_dir = dest / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    page_pngs, has_text_layer = _render_pages(original_path, pages_dir, fmt)
    if not page_pngs:
        shutil.rmtree(dest, ignore_errors=True)
        raise RuntimeError("render_failed")

    phash = average_phash(Image.open(page_pngs[0]))
    for entry in existing.values():
        if entry.phash and phash_distance(phash, entry.phash) <= phash_threshold:
            shutil.rmtree(dest, ignore_errors=True)
            logger.info("dataset_ingest_skip_phash doc_id=%s", doc_id)
            return "dupe"

    tess_payload = _ocr_pages(page_pngs, engine_name="tesseract")
    rapid_payload = _ocr_pages(page_pngs, engine_name="rapidocr")
    (dest / "ocr_tesseract.json").write_text(
        json.dumps(tess_payload, indent=2) + "\n", encoding="utf-8"
    )
    (dest / "ocr_rapidocr.json").write_text(
        json.dumps(rapid_payload, indent=2) + "\n", encoding="utf-8"
    )

    text = tess_payload.get("full_text") or rapid_payload.get("full_text") or ""
    ground_truth = _draft_ground_truth(
        document_type=document_type,
        text=text,
        country=country,
        issuer=issuer,
    )
    metadata = DocumentMetadata(
        doc_id=doc_id,
        document_type=document_type,
        country=country,
        issuer=issuer,
        variant=variant,
        source=SourceInfo(
            kind=source_kind,  # type: ignore[arg-type]
            ref=source_ref,
            licence_or_consent_id=licence_or_consent_id,
        ),
        capture=CaptureInfo(
            format=fmt,  # type: ignore[arg-type]
            origin=capture_origin,  # type: ignore[arg-type]
            has_text_layer=has_text_layer,
            conditions=capture_conditions,
        ),
        pages=len(page_pngs),
        sha256=digest,
        phash=phash,
        synthetic=synthetic,
        contains_real_pii=contains_real_pii,
        retention_until=None,
        annotation=AnnotationInfo(status="draft"),
    )
    (dest / "metadata.json").write_text(
        metadata.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    (dest / "ground_truth.json").write_text(
        ground_truth.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )

    rel_dir = dest.relative_to(training_root).as_posix()
    entry = ManifestEntry(
        doc_id=doc_id,
        document_type=document_type,
        country=country,
        issuer=issuer,
        variant=variant,
        rel_dir=rel_dir,
        sha256=digest,
        phash=phash,
        pages=len(page_pngs),
        source_kind=source_kind,
        annotation_status="draft",
        synthetic=synthetic,
        contains_real_pii=contains_real_pii,
        capture_origin=capture_origin,
        capture_conditions=list(capture_conditions),
    )
    _append_manifest(training_root, entry)
    existing[digest] = entry
    logger.info(
        "dataset_ingest_ok doc_id=%s type=%s variant=%s pages=%s",
        doc_id,
        document_type,
        variant,
        len(page_pngs),
    )
    return "ok"


def _render_pages(
    original: Path, pages_dir: Path, fmt: str
) -> tuple[list[Path], bool]:
    out: list[Path] = []
    has_text = False
    if fmt == "pdf":
        doc = fitz.open(original)
        try:
            for index in range(len(doc)):
                page = doc.load_page(index)
                text = (page.get_text("text") or "").strip()
                if text:
                    has_text = True
                png_bytes = render_pdf_page_png(original, index, dpi=RENDER_DPI)
                target = pages_dir / f"page_{index + 1:03d}.png"
                target.write_bytes(png_bytes)
                out.append(target)
        finally:
            doc.close()
        return out, has_text

    image = Image.open(original)
    image.load()
    if getattr(image, "n_frames", 1) > 1:
        for index in range(image.n_frames):
            image.seek(index)
            frame = image.convert("RGB")
            target = pages_dir / f"page_{index + 1:03d}.png"
            frame.save(target)
            out.append(target)
    else:
        target = pages_dir / "page_001.png"
        image.convert("RGB").save(target)
        out.append(target)
    return out, False


def _ocr_pages(page_pngs: list[Path], *, engine_name: str) -> dict:
    engine = get_ocr_engine(engine_name)
    pages: list[dict] = []
    texts: list[str] = []
    for index, png in enumerate(page_pngs, start=1):
        result = engine.extract_text(png.read_bytes())
        payload = ocr_result_to_dict(result)
        payload["page"] = index
        pages.append(payload)
        if result.text:
            texts.append(result.text)
    return {
        "engine": engine_name,
        "pages": pages,
        "full_text": "\n".join(texts),
        "page_count": len(pages),
    }


def _draft_ground_truth(
    *,
    document_type: str,
    text: str,
    country: str | None,
    issuer: str | None,
) -> GroundTruth:
    classification = classify_document(text, hinted_document_type=document_type)
    # Prefer host hint for draft labels; classification still runs for side effects.
    _ = classification
    fields_out, _warnings, _status, _extras = extract_for_type(
        document_type, text, source_page=1
    )
    spec = get_document_type(document_type)
    keys = list(spec.fields.keys()) if spec else list(fields_out.keys())
    gt_fields: dict[str, GroundTruthField] = {}
    for key in keys:
        item = fields_out.get(key)
        value = None if item is None else item.value
        if value is None:
            gt_fields[key] = GroundTruthField(state="missing_in_document", value=None)
        else:
            raw = None if item is None else item.raw_text
            gt_fields[key] = GroundTruthField(
                state="present",
                value=value,
                evidence={"page": 1, "text": (raw or str(value))[:512], "bbox": None},
            )
    return GroundTruth(
        document_type=document_type,
        country=country,
        issuer=issuer,
        fields=gt_fields,
    )


def _load_manifest_index(training_root: Path) -> dict[str, ManifestEntry]:
    path = manifest_path(training_root)
    out: dict[str, ManifestEntry] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = ManifestEntry.model_validate(json.loads(line))
        except Exception:  # noqa: BLE001
            continue
        out[entry.sha256] = entry
    return out


def _append_manifest(training_root: Path, entry: ManifestEntry) -> None:
    path = manifest_path(training_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(entry.model_dump_json() + "\n")


def _next_doc_id(document_type: str, existing: dict[str, ManifestEntry]) -> str:
    prefix = "".join(ch for ch in document_type.upper() if ch.isalnum())[:6] or "DOC"
    used = {e.doc_id for e in existing.values()}
    for index in range(1, 100_000):
        candidate = f"{prefix}_{index:04d}"
        if candidate not in used:
            return candidate
    raise RuntimeError("doc_id_space_exhausted")
