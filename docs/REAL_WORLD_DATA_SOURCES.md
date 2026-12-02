# Where to get legitimate real-world test data

**Do not scrape identity documents from the open web.** Random ID photos, forum uploads, school portals, or search-engine image harvests are out of scope for this project.

## Allowed sources

| Source kind | Examples | How to use |
|-------------|----------|------------|
| `official_specimen` | Gov sample / “digital certificate” PDFs published for illustration | Ingest with `licence_or_consent_id` = published sample ID + URL in `source-ref` |
| `team_made` | Synthetic layouts you design (fake names) | `scripts/seed_team_made_specimens.py` or render your own PDFs |
| `consented_worker` | Redacted scans from workers who signed consent | Drop into a folder → `app.dataset ingest` with consent ID |
| `partner` | Partner-supplied redacted packs under contract | Same as consented; keep binaries gitignored |
| Public research sets | FUNSD / CORD / SROIE (layout research only) | See `training_data/public_datasets/*/SOURCE.md` — **not** for shipping AU ID accuracy claims |

## Known official specimen URLs (start here)

| Document | Official sample | Notes |
|----------|-----------------|-------|
| NSW vehicle registration | https://www.service.nsw.gov.au/system/files/2022-02/digital-certificate-of-registration.pdf | Service NSW “Steve Citizen” illustration — already used as baseline specimen |
| WA WWC resources | https://www.wa.gov.au/government/document-collections/working-children-check-resources | Forms/guides; **application forms ≠ WWCC cards** |
| Vic WWCC explained | https://www.vic.gov.au/check-explained | Describes card fields; specimen layouts in regs are schematic |
| Immunisation (AIR) | Services Australia help pages show **UI screenshots**, not full public specimen packs | Prefer team-made AIR-like templates with fake names |

Always record: `source-kind`, `source-ref` (URL), `licence-or-consent-id`.

## What you should send the team

1. Drop PDFs/PNGs into `tmp/incoming/<type>/` (fake or consented only).  
2. Run ingest + verify + real eval (see `RUNBOOK.md`).  
3. Grow toward D3: ≥20 verified × 5 types (WWCC, drivers_licence, vaccination, vevo, vehicle_registration).

## Stress-testing without scraping

```bash
# More synthetic layouts / issuers
python scripts/generate_scenario_fixtures.py
python -m app.eval --min-field-exact 0.95

# Capture-condition recipes (skew/glare/compression)
# see tests/scenarios/matrix.yaml + app/testing/augment.py

# Real suite (separate scoreboard)
python -m app.eval --manifest training_data/annotations/manifest.jsonl \
  --input training_data --report reports/real_world_eval.json
```
