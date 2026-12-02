"""Dataset ingest, validation, and stats for AecusCare training data."""

from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
SCHEMAS_DIR = PACKAGE_ROOT / "schemas"
REPO_ROOT = PACKAGE_ROOT.parents[1]
DEFAULT_TRAINING_ROOT = REPO_ROOT / "training_data"
