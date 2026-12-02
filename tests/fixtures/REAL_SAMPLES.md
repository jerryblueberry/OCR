# Real-sample test set (consent required)

Synthetic fixtures prove **no regressions**. They do **not** prove production accuracy.

## Target

Collect **30–50 consented, anonymized** documents per important type:

- first_aid_certificate, wwcc, drivers_licence, passport, ndis_worker_screening, police_check

Include mix of: digital PDF, clean scan, phone photo.

## Layout

```text
tests/fixtures/<document_type>/
  real_001.json          # {"text": "...", "quality": "phone_photo", "issuer": "..."}
  real_001.expected.json # {"document_type": "...", "fields": {...}}
```

`quality` must be one of: `synthetic` | `digital_pdf` | `scan` | `phone_photo`

## Metrics (never merge scoreboards)

```bash
python -m app.eval
python -m app.eval --issuer-holdout --gate-issuer-holdout
```

Track:

1. Field exact-match (per quality bucket)
2. **Wrong-but-completed rate** (target &lt; 1%)
3. Needs-review rate (manual cost)
4. High-confidence (≥0.85) accuracy (should be ≥ ~85%)

Strip real PII before committing; prefer redacted text fixtures or private eval packs outside git.
