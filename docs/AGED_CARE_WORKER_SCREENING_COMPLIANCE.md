# Aged Care Worker Screening → OCR compliance

**Source:** *Aged Care Worker Screening Guidance Material* v2.0 (March 2026), health.gov.au — rules from **1 November 2025** (Aged Care Act 2024 / Aged Care Rules 2025).  
**Pipeline:** `0.20.1` · Default `compliance_profile=aged_care`

## What OCR does vs what providers must do

| Guidance duty | OCR | Provider / host |
|---------------|-----|-----------------|
| Police **or** NDIS clearance per worker | Validates **one document** at a time | Decide which credential satisfies the worker; maintain register |
| Police &lt; **3 years** from issue | `POLICE_CHECK_FRESH` (1095 days) | Refuse expired certificates |
| NDIS clearance **5 years** / status | `NDIS_CLEARANCE_IN_DATE`, `NDIS_STATUS_CLEARANCE`, `NDIS_ID_PRESENT` | Verify via WSU evidence / NDIS portal when registered NDIS provider |
| Statutory declaration (pending start and/or overseas after 16) | Type `statutory_declaration` extract + review note | Decide when required; supervise pending starts |
| Table 1 precluding offences (standard vs CHSP/NATSIFACP) | `POLICE_DISCLOSABLE_OUTCOMES` → **review** only | Legal/HR adjudication — **OCR never auto-excludes** |
| Record keeping 7 years (Appendix 2) | Returns extractable fields | Store register + certified copies |

Request knobs (optional):

- `compliance_profile`: `aged_care` (default) | `generic`
- `provider_program`: `standard` | `chsp_natsifacp` (wording on disclosable review only)

---

## Document types

### Police certificate (`police_check`)

Guidance §3.1 — nationwide check; must show **name, DOB, issue date, reference**.

Compliance (aged_care):

- `POLICE_CHECK_FRESH` — fail if issue age &gt; 3 years  
- `POLICE_NAME_PRESENT` / `POLICE_ISSUE_DATE_PRESENT` / `POLICE_REFERENCE_PRESENT`  
- `POLICE_DOB_PRESENT` — warn if missing  
- `POLICE_NO_DISCLOSABLE` or `POLICE_DISCLOSABLE_OUTCOMES` (review)

**SA Aged Care Sector Employment Check** — variant `sa_aged_care_sector_employment_check` (same core fields; recognised as police-equivalent under guidance for SA).

### NDIS Worker Screening Clearance (`ndis_worker_screening`)

Guidance §3.2 — valid **5 years**; verify name, ID, issue/expiry; excluded/suspended → cannot work.

Compliance:

- `NDIS_ID_PRESENT`  
- `NDIS_STATUS_CLEARANCE` — fail on excluded/suspended/refused  
- `NDIS_CLEARANCE_IN_DATE` — fail if expired; warn if ≤60 days  

### Statutory declaration (`statutory_declaration`)

Guidance §3.3–3.4 — required when starting while a check is **pending**, and/or when the person has been a citizen/PR of another country after turning 16 (with a police certificate). Not a substitute for an **expired** police certificate.

OCR extracts name, declaration date, witness, purpose hints (`pending_check` / `overseas_residency`). Host confirms necessity and offence wording.

---

## Appendix 2 register mapping (host)

| Register column | Typical OCR source |
|-----------------|--------------------|
| Name | `full_name` |
| Date of birth | `date_of_birth` |
| Address | `residential_address` (if present) |
| Police ref / NDIS ID | `document_number` / `afp_reference` / `worker_screening_id` |
| Date of issue | `issue_date` / `as_at_date` / `declaration_date` |
| Date of expiry | `expiry_date` (NDIS; police often issue-only → host computes +3y) |
| Copy on file | Host |
| Supervisor reviewing | Host |

---

## Compliance codes (quick reference)

| Code | Severity when failing | Meaning |
|------|----------------------|---------|
| `POLICE_CHECK_FRESH` | fail | Older than 3 years (aged care) |
| `POLICE_DISCLOSABLE_OUTCOMES` | warn → overall **review** | Provider must apply Table 1 |
| `NDIS_STATUS_CLEARANCE` | fail | Excluded / suspended / refused |
| `NDIS_CLEARANCE_IN_DATE` | fail / warn | Expired or expiring soon |
| `STAT_DEC_PROVIDER_REVIEW` | info | Host must confirm declaration is required |

---

## Out of scope for OCR

- Auto-applying murder / sexual assault / CHSP dishonesty tables to terminate employment  
- Multi-document “worker screening pack” portfolio API (host composes per-doc results)  
- Forensic authenticity of certificates  
- 7-year retention storage (separate from extraction retention)

See also: [`ocr-nov-1-review-doc.md`](ocr-nov-1-review-doc.md), [`SYSTEM_GUIDE.md`](SYSTEM_GUIDE.md), [`RUNBOOK.md`](RUNBOOK.md).
