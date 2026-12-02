#!/usr/bin/env python3
"""Train a LightGBM candidate ranker from fixtures + corrections + hard negatives.

Usage (from repo root):
  python scripts/train_candidate_ranker.py
  python scripts/train_candidate_ranker.py --out models/candidate_ranker.txt
  python scripts/train_candidate_ranker.py --group-cv --calibrate
  python scripts/seed_synthetic_corrections.py && python scripts/train_candidate_ranker.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.extractors.candidate_features import (  # noqa: E402
    FEATURE_NAMES,
    candidate_feature_dict,
    feature_vector,
)
from app.extractors.label_anchored import Candidate  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
CORRECTIONS = ROOT / "data" / "corrections.jsonl"

_DATE_RE = re.compile(
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4}|\d{4}-\d{2}-\d{2}"
)


def _load_correction_pairs() -> list[tuple[str, str, str, str | None]]:
    """Positive labels from reviewer PATCH JSONL.

    Returns (field_key, correct_value, document_type, ocr_wrong_or_none).
    """
    pairs: list[tuple[str, str, str, str | None]] = []
    if not CORRECTIONS.is_file():
        return pairs
    for line in CORRECTIONS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        value = row.get("corrected_value")
        if value is None or isinstance(value, list):
            continue
        text = str(value).strip()
        if len(text) < 2:
            continue
        ocr = row.get("ocr_value")
        ocr_text = str(ocr).strip() if ocr is not None and not isinstance(ocr, list) else None
        if ocr_text and ocr_text.lower() == text.lower():
            ocr_text = None
        pairs.append(
            (
                str(row.get("field") or "field"),
                text,
                str(row.get("document_type") or "unknown"),
                ocr_text if ocr_text and len(ocr_text) >= 1 else None,
            )
        )
    return pairs


def _load_expected_pairs() -> list[tuple[str, str, str, str | None]]:
    """Return (field_key, correct_value, document_type, None) from fixture packs."""
    pairs: list[tuple[str, str, str, str | None]] = []
    if not FIXTURES.exists():
        return pairs
    for type_dir in sorted(FIXTURES.iterdir()):
        if not type_dir.is_dir() or type_dir.name.startswith("_"):
            continue
        for expected_path in sorted(type_dir.glob("*.expected.json")):
            data = json.loads(expected_path.read_text(encoding="utf-8"))
            doc_type = data.get("document_type") or type_dir.name
            for key, value in (data.get("fields") or {}).items():
                if value is None:
                    continue
                if isinstance(value, list):
                    continue
                text = str(value).strip()
                if len(text) < 2:
                    continue
                pairs.append((key, text, doc_type, None))
    return pairs


def _ocr_variants(correct: str) -> list[str]:
    """Positive OCR-noise variants still treated as correct after normalisation cues."""
    out: list[str] = []
    if " " in correct:
        out.append(re.sub(r"\s+", "  ", correct))
    if any(ch.isdigit() for ch in correct):
        mild = correct.replace("0", "O", 1) if "0" in correct else correct.replace("1", "l", 1)
        if mild != correct:
            out.append(mild)
    return out


def _distractors(
    correct: str,
    field_key: str,
    *,
    pool_by_field: dict[str, list[str]],
    rng: random.Random,
) -> list[str]:
    """Synthetic wrong candidates near the correct value + cross-sample hard negatives."""
    out: list[str] = []
    key = field_key.lower()
    if _DATE_RE.fullmatch(correct.strip()) or "date" in key:
        out.extend(["01/01/1990", "31/12/2099", "not a date", "November", "VEMBER", "22 November"])
    out.extend(
        [
            "EXAMPLE RTO",
            "UNKNOWN",
            "Certificate of Completion",
            "Working with Children",
            "Registration Number",
            correct[::-1][: min(12, len(correct))],
            correct[: max(1, len(correct) // 2)],
            correct[max(1, len(correct) // 3) :],
        ]
    )
    if any(ch.isdigit() for ch in correct):
        out.extend(
            [
                "000000",
                re.sub(r"\d", "0", correct)[:24],
                correct + "X",
                correct.replace("-", ""),
            ]
        )
    if "name" in key or key in {"full_name", "issuing_body"}:
        out.extend(
            [
                "Office of the",
                "New South Wales",
                "Date of Birth",
                "Applicant Name",
                "Certificate issued by",
                "Services Australia",
            ]
        )
    if "number" in key or key.endswith("_id") or "policy" in key:
        out.extend(["TASMANIA", "ORIENT991CERTIFICATEIS", "APP000000", "WWC0000000E"])
    if key in {"state_or_territory", "country"}:
        out.extend(["ZZ", "Unknown State", "Narnia", "AUSTRALIAN"])
    others = [v for v in pool_by_field.get(field_key, []) if v.lower() != correct.lower()]
    if others:
        out.extend(rng.sample(others, k=min(3, len(others))))
    seen = {correct.lower()}
    unique: list[str] = []
    for d in out:
        if not d or d.lower() in seen:
            continue
        seen.add(d.lower())
        unique.append(d)
    return unique


def build_training_rows(
    *,
    seed: int = 17,
) -> tuple[list[list[float]], list[int], list[str]]:
    """Return X, y, and group labels (document_type) for GroupKFold."""
    xs: list[list[float]] = []
    ys: list[int] = []
    groups: list[str] = []
    rng = random.Random(seed)
    pairs = _load_expected_pairs() + _load_correction_pairs()
    pool_by_field: dict[str, list[str]] = defaultdict(list)
    for field_key, correct, _doc, _ocr in pairs:
        pool_by_field[field_key].append(correct)

    for field_key, correct, doc_type, ocr_wrong in pairs:
        label = field_key.replace("_", " ")
        positives = [correct] + _ocr_variants(correct)
        for pos_text in positives:
            pos = Candidate(raw=pos_text, label=label, score=0.9)
            feats = candidate_feature_dict(
                pos, field_key=field_key, known_labels=[label]
            )
            xs.append(feature_vector(feats))
            ys.append(1)
            groups.append(doc_type)
        wrongs = _distractors(correct, field_key, pool_by_field=pool_by_field, rng=rng)
        if ocr_wrong:
            wrongs = [ocr_wrong] + wrongs
        for wrong in wrongs:
            neg = Candidate(raw=wrong, label=None, score=0.4)
            nfeats = candidate_feature_dict(neg, field_key=field_key)
            xs.append(feature_vector(nfeats))
            ys.append(0)
            groups.append(doc_type)
    return xs, ys, groups


def build_training_matrix(
    *,
    seed: int = 17,
) -> tuple[list[list[float]], list[int]]:
    xs, ys, _groups = build_training_rows(seed=seed)
    return xs, ys


def _group_kfold_indices(
    groups: list[str],
    *,
    n_splits: int,
    seed: int,
) -> list[tuple[Any, Any]]:
    """GroupKFold without sklearn — whole document_type groups stay in one fold."""
    import numpy as np

    unique = sorted(set(groups))
    rng = random.Random(seed)
    rng.shuffle(unique)
    folds: list[list[str]] = [[] for _ in range(n_splits)]
    for i, g in enumerate(unique):
        folds[i % n_splits].append(g)
    out: list[tuple[Any, Any]] = []
    group_arr = np.array(groups)
    indices = np.arange(len(groups))
    for fold_groups in folds:
        if not fold_groups:
            continue
        mask = np.isin(group_arr, fold_groups)
        va = indices[mask]
        tr = indices[~mask]
        if len(va) == 0 or len(tr) == 0:
            continue
        out.append((tr, va))
    return out


def _data_hash(xs: list[list[float]], ys: list[int]) -> str:
    h = hashlib.sha256()
    h.update(str(len(xs)).encode())
    h.update(str(sum(ys)).encode())
    if xs:
        h.update(repr(xs[0][:8]).encode())
        h.update(repr(xs[-1][:8]).encode())
    return h.hexdigest()[:12]


def _isotonic_map(scores: list[float], labels: list[int]) -> dict[str, list[float]]:
    """Simple piecewise isotonic calibration table (score → calibrated)."""
    pairs = sorted(zip(scores, labels), key=lambda p: p[0])
    if len(pairs) < 5:
        return {"x": [0.0, 1.0], "y": [0.0, 1.0]}
    # Pool adjacent equal scores
    bins: list[list[float]] = []
    bin_labels: list[list[int]] = []
    cur_s: list[float] = []
    cur_y: list[int] = []
    last = None
    for s, y in pairs:
        if last is not None and abs(s - last) > 1e-9 and cur_s:
            bins.append(cur_s)
            bin_labels.append(cur_y)
            cur_s, cur_y = [], []
        cur_s.append(s)
        cur_y.append(y)
        last = s
    if cur_s:
        bins.append(cur_s)
        bin_labels.append(cur_y)
    means = [sum(ys) / len(ys) for ys in bin_labels]
    # Enforce non-decreasing (PAV-lite)
    for i in range(1, len(means)):
        if means[i] < means[i - 1]:
            means[i] = means[i - 1]
    xs = [sum(b) / len(b) for b in bins]
    return {"x": xs, "y": means}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train LightGBM candidate ranker")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "models" / "candidate_ranker.txt",
        help="Output model path",
    )
    parser.add_argument("--rounds", type=int, default=120, help="Boosting rounds")
    parser.add_argument("--seed", type=int, default=17, help="RNG seed for hard negatives")
    parser.add_argument(
        "--group-cv",
        action="store_true",
        help="Run GroupKFold by document_type and report fold AUC/logloss",
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Fit isotonic calibration on a held-out group fold; write metadata",
    )
    parser.add_argument(
        "--n-splits",
        type=int,
        default=5,
        help="GroupKFold splits when --group-cv",
    )
    args = parser.parse_args(argv)

    try:
        import lightgbm as lgb
        import numpy as np
    except ImportError:
        print("lightgbm and numpy are required", file=sys.stderr)
        return 1

    xs, ys, groups = build_training_rows(seed=args.seed)
    if len(xs) < 10 or sum(ys) < 3:
        print("Not enough training rows from fixtures.", file=sys.stderr)
        return 1

    x_arr = np.array(xs, dtype=np.float64)
    y_arr = np.array(ys, dtype=np.float64)
    pos = float(y_arr.sum())
    neg = float(len(y_arr) - pos)
    scale_pos_weight = max(1.0, neg / max(pos, 1.0))
    data_hash = _data_hash(xs, ys)
    pipeline = settings.PIPELINE_VERSION

    cv_metrics: list[dict] = []
    calibration: dict | None = None
    if args.group_cv or args.calibrate:
        n_splits = min(args.n_splits, len(set(groups)))
        if n_splits < 2:
            print("Not enough groups for CV", file=sys.stderr)
            return 1
        fold_splits = _group_kfold_indices(groups, n_splits=n_splits, seed=args.seed)
        val_scores: list[float] = []
        val_labels: list[int] = []
        for fold, (tr, va) in enumerate(fold_splits):
            train = lgb.Dataset(x_arr[tr], label=y_arr[tr], feature_name=FEATURE_NAMES)
            params = {
                "objective": "binary",
                "metric": "binary_logloss",
                "verbosity": -1,
                "num_leaves": 47,
                "learning_rate": 0.06,
                "min_data_in_leaf": 2,
                "feature_fraction": 0.85,
                "bagging_fraction": 0.85,
                "bagging_freq": 1,
                "scale_pos_weight": scale_pos_weight,
                "seed": args.seed + fold,
            }
            booster = lgb.train(params, train, num_boost_round=args.rounds)
            preds = booster.predict(x_arr[va])
            logloss = float(
                -np.mean(
                    y_arr[va] * np.log(np.clip(preds, 1e-6, 1 - 1e-6))
                    + (1 - y_arr[va]) * np.log(np.clip(1 - preds, 1e-6, 1 - 1e-6))
                )
            )
            # AUC
            order = np.argsort(preds)
            ranks = np.empty_like(order, dtype=float)
            ranks[order] = np.arange(len(preds))
            pos_mask = y_arr[va] == 1
            n_pos = float(pos_mask.sum())
            n_neg = float((~pos_mask).sum())
            auc = 0.5
            if n_pos > 0 and n_neg > 0:
                auc = float(
                    (ranks[pos_mask].sum() - n_pos * (n_pos - 1) / 2) / (n_pos * n_neg)
                )
            cv_metrics.append({"fold": fold, "logloss": logloss, "auc": auc})
            if args.calibrate and fold == 0:
                val_scores = [float(p) for p in preds]
                val_labels = [int(y) for y in y_arr[va]]
        if args.calibrate and val_scores:
            calibration = _isotonic_map(val_scores, val_labels)

    train = lgb.Dataset(x_arr, label=y_arr, feature_name=FEATURE_NAMES)
    params = {
        "objective": "binary",
        "metric": "binary_logloss",
        "verbosity": -1,
        "num_leaves": 47,
        "learning_rate": 0.06,
        "min_data_in_leaf": 2,
        "feature_fraction": 0.85,
        "bagging_fraction": 0.85,
        "bagging_freq": 1,
        "scale_pos_weight": scale_pos_weight,
        "seed": args.seed,
    }
    booster = lgb.train(params, train, num_boost_round=args.rounds)

    versioned = (
        args.out.parent / f"ranker_{pipeline}_{data_hash}.txt"
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    booster.save_model(str(args.out))
    booster.save_model(str(versioned))

    meta = {
        "pipeline_version": pipeline,
        "data_hash": data_hash,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rows": len(ys),
        "positives": int(pos),
        "negatives": int(neg),
        "scale_pos_weight": scale_pos_weight,
        "rounds": args.rounds,
        "seed": args.seed,
        "feature_names": FEATURE_NAMES,
        "model_path": str(args.out.as_posix()),
        "versioned_path": str(versioned.as_posix()),
        "group_cv": cv_metrics,
        "calibration": calibration,
        "per_field_min_score_default": settings.CANDIDATE_RANKER_MIN_SCORE,
    }
    meta_path = args.out.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    versioned.with_suffix(".meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )

    print(
        f"Wrote {args.out} and {versioned} rows={len(ys)} positives={int(pos)} "
        f"negatives={int(neg)} scale_pos_weight={scale_pos_weight:.2f} rounds={args.rounds} "
        f"data_hash={data_hash}"
    )
    if cv_metrics:
        mean_auc = sum(m["auc"] for m in cv_metrics) / len(cv_metrics)
        mean_ll = sum(m["logloss"] for m in cv_metrics) / len(cv_metrics)
        print(f"group_cv mean_auc={mean_auc:.4f} mean_logloss={mean_ll:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
