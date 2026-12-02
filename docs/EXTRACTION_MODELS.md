# Configurable Extraction Models (v0.15)

Declarative, versioned extraction definitions — Mindee-style “models” — above the existing OCR / specialised / generic engine. **No trained network is created when you publish a model.** The LightGBM ranker and OCR engines remain platform-managed.

## Three concepts (do not conflate)

| Concept | What it is | Example |
|---|---|---|
| **Extraction model** | Versioned field schema + aliases + validators (this doc) | `forklift_licence` v2 |
| **Processing model** | Pipeline behaviour / OCR engine / DPI / feature flags | `PIPELINE_VERSION=0.16.0` |
| **ML artifact** | Optional candidate ranker binary | `models/candidate_ranker.txt` → `lightgbm_<sha8>` |

Built-in YAML types under `app/registry/*.yaml` are exposed as read-only published models (`source=yaml`, `version=1`). They are not migrated or deleted.

## Definition schema (closed set)

Only these field types and operators are allowed (enforced by Pydantic `Literal`s):

- **Types:** `string`, `person_name`, `date`, `identifier`, `number`, `region`, `country`, `email`, `phone`, `address`, `enum`, `code_list`
- **Strategies:** `specialised`, `label_anchored`, `spatial`, `candidate_ranking`, `discovery`
- **Normalisers:** `date_au`, `upper`, `lower`, `person_name`, `document_number`, `state`
- **Per-field validation:** `regex` (≤300 chars, compile-checked), `enum`, `min_length` / `max_length`, `date_not_future`, `date_after_field`
- **Document validators:** existing names only (`expiry_after_issue`, `issue_not_future`, …)

Definitions compile to the existing `DocumentTypeSpec` / `FieldSpec` so generic extraction, ranker, gap-fill, grounding and validators run unchanged.

## Example: `forklift_licence`

```json
{
  "key": "forklift_licence",
  "name": "Forklift Licence AU",
  "description": "High-risk work licence (forklift)",
  "document_type": "generic",
  "country_profile": "AU",
  "classification_keywords": {"forklift": 5, "high risk work": 4, "licence": 2},
  "title_phrases": ["forklift", "high risk work"],
  "fields": [
    {
      "key": "full_name",
      "type": "person_name",
      "required": true,
      "aliases": ["Name", "Cardholder", "Licence holder"]
    },
    {
      "key": "licence_number",
      "type": "identifier",
      "required": true,
      "aliases": ["Licence No", "Licence Number", "Card Number"]
    },
    {
      "key": "expiry_date",
      "type": "date",
      "required": true,
      "aliases": ["Expiry", "Valid to", "Expires"],
      "normaliser": "date_au",
      "validation": { "date_not_future": false }
    },
    {
      "key": "class_code",
      "type": "enum",
      "aliases": ["Class", "Licence class"],
      "validation": { "enum": ["LF", "LO", "LB"] }
    }
  ],
  "strategies": ["label_anchored", "spatial", "candidate_ranking", "discovery"],
  "confidence_threshold": 0.8,
  "document_validators": ["expiry_after_issue"]
}
```

When `document_type` is a specialised engine type (e.g. `drivers_licence`), the specialised extractor runs first; generic fill only writes null fields. Extra fields defined only in the model come from the generic pass.

## API walkthrough

All endpoints require `X-API-Key`.

```bash
# 1. Create model + draft v1
curl -s -X POST http://127.0.0.1:8001/api/v1/models \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"definition": { ...forklift_licence... }}'

# 2. Validate
curl -s -X POST http://127.0.0.1:8001/api/v1/models/forklift_licence/versions/1/validate \
  -H "X-API-Key: $KEY"

# 3. Publish (immutable afterwards)
curl -s -X POST http://127.0.0.1:8001/api/v1/models/forklift_licence/versions/1/publish \
  -H "X-API-Key: $KEY"

# 4. New draft from latest (= v2)
curl -s -X POST http://127.0.0.1:8001/api/v1/models/forklift_licence/versions \
  -H "X-API-Key: $KEY"

# 5. Playground (upload or URL; no persist)
curl -s -X POST http://127.0.0.1:8001/api/v1/models/forklift_licence/test \
  -H "X-API-Key: $KEY" \
  -F version=1 -F file=@./sample.jpg

# 6. Process with a published model
curl -s -X POST http://127.0.0.1:8001/api/v1/documents/process \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"file_url":"https://res.cloudinary.com/.../x.jpg","model_id":"forklift_licence"}'
```

### Endpoints

| Method | Path | Notes |
|---|---|---|
| `POST` | `/api/v1/models` | Create + draft v1 |
| `GET` | `/api/v1/models` | DB models + YAML built-ins |
| `GET` | `/api/v1/models/{key}` | Details + versions |
| `POST` | `/api/v1/models/{key}/versions` | New draft from latest |
| `PUT` | `/api/v1/models/{key}/versions/{v}` | Update draft (409 if published) |
| `POST` | `/api/v1/models/{key}/versions/{v}/validate` | Compile check |
| `POST` | `/api/v1/models/{key}/versions/{v}/publish` | Publish |
| `POST` | `/api/v1/models/{key}/test` | Playground (multipart file or `file_url`) |
| `GET` | `/api/v1/documents/{id}/ocr` | Stored page texts + line bboxes |

`POST /api/v1/documents/process` accepts optional `model_id` / `model_version`. When omitted, the legacy hint / alias / `target_fields` path is unchanged.

## Response metadata (additive)

`DocumentExtractionResponse` may include:

- `extraction_model`, `extraction_model_version`
- `ocr_engine`, `ranker_version` (`lightgbm_<sha8>` or `heuristic_v1`)
- `field_candidates` — top alternatives per field for review UI
- `pipeline_version`

These stamps are also stored in `extraction_data` (Postgres).

## Storage

- `extraction_models` — workspace-scoped key, name, description
- `model_versions` — version int, status `draft|published|deprecated`, JSONB `definition`, `definition_sha256`

Published versions are immutable; edits require a new draft (`version + 1`).

## Runtime merge order

1. Compile definition → `DocumentTypeSpec`
2. If `specialised` strategy and engine type exists → specialised extractor
3. Generic label / spatial / ranker → fill nulls only
4. Discovery merge, local gap-fill, global grounding, document validators, status
5. Declarative per-field validation (`FIELD_INVALID` is blocking; value nulled)
6. Drop fields not in the model; collect candidates

## Out of scope (later milestones)

- React Document AI Studio UI
- Review-task / dataset / eval tables
- New ML training or job queue
