# AecusCare ↔ OCR training & contract guide

Target: OCR pipeline **0.12.0+**  
Host: React + Express + Mongo/Cloudinary (source of truth for confirmed certs)

## Integration model

Worker picks residency → required cert list → Add → Cloudinary upload → Node calls OCR with URL + context → review → confirm → Mongo.

OCR owns Postgres review copy only. **No Mongo writes from OCR.**

## Process request (additive)

```json
{
  "file_url": "https://res.cloudinary.com/.../file.pdf",
  "file_type_hint": "application/pdf",
  "mime_type": "application/pdf",
  "residency_status": "Citizen",
  "certification_type_name": "CPR/First Aid Certificate",
  "expected_document_type": "first_aid_certificate",
  "hinted_document_type": "first_aid_certificate",
  "target_fields": ["number", "dateOfCompletion", "issuedDate", "expiryDate", "issuer"],
  "locale": "en-AU",
  "worker_display_name": "Jane Doe",
  "worker_registered_name": "Jane Doe",
  "force": false
}
```

Aliases (either works):

| Preferred (host) | Legacy OCR |
|---|---|
| `expected_document_type` | `hinted_document_type` |
| `certification_type_name` | resolved via `document_aliases.yaml` |
| `worker_display_name` | `worker_registered_name` |
| `file_type_hint` | `mime_type` |

Rules:

- Prefer `expected_document_type` / resolved hint — **extract locked to hint**; classifier rivals stay in `top_candidate_types`; clash → `HINT_MISMATCH`.
- When `target_fields` is set → `host_field_mode: true` and `fields` keys are **Mongo camelCase**. Internal OCR keys in `extras.fields_internal`.
- Without `target_fields` → legacy snake_case response (unchanged for old callers).
- Dates in `fields.*.value`: **`dd/mm/yyyy`**. Node converts to ISO on save.
- Every `target_fields` key is always returned (`null` + `FIELD_MISSING` if absent).

## Host cert name → OCR slug

See [`app/registry/document_aliases.yaml`](../app/registry/document_aliases.yaml).

## Field projection (OCR → Mongo)

| Host key | Typical OCR sources |
|---|---|
| `number` | `document_number`, `certificate_number`, `policy_number` |
| `issuedDate` | `issue_date`, `grant_date` |
| `dateOfCompletion` | `completion_date`, `issue_date` |
| `expiryDate` | `expiry_date` |
| `issuer` | `issuing_body` |
| `licenseNo` | `document_number` (drivers) |
| `workerScreeningId` | `worker_screening_id` |
| `policeRefNo` | `afp_reference` |
| `state` | `state_or_territory` (NSW…NT) |
| `subclass` | `visa_subclass` |
| `visaConditions` / `workRights` | `visa_conditions` |
| `degree` | `qualification_title` (list) |
| `insuranceType` | `cover_type` (list) |

## Citizen pack priority (P0)

Train fixtures under `tests/fixtures/packs/citizen/` for:

1. Education → `qualification_certificate`
2. Citizenship/Passport/Birth → `passport` (+ variants)
3. CPR/First Aid → `first_aid_certificate`
4. Digital National Police → `police_check`
5. Driving Licence → `drivers_licence`
6. NDIS Worker Screening → `ndis_worker_screening`
7. Vehicle Insurance → `insurance_policy` / segments
8. WWCC → `wwcc` (+ NSW/QLD variants)

Eval: `python -m app.eval --min-field-exact 0.95`

## Success

Given a First Aid Cloudinary URL with `expected_document_type=first_aid_certificate` and host `target_fields`, OCR returns `needs_review`/`completed` JSON whose `fields` keys match the cert drawer 1:1, dates `dd/mm/yyyy`, compliance filled, legacy callers without `target_fields` unchanged.
