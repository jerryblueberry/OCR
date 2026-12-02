# Frontend guide: two ways to call `POST /process`

For the Node/React (or Cursor frontend) agent integrating AecusCare OCR.

**Base URL (dev):** `http://127.0.0.1:8001`  
**Endpoint:** `POST /api/v1/documents/process`  
**Auth:** `X-API-Key: <INTERNAL_API_KEY>` (or `Authorization: Bearer <INTERNAL_API_KEY>`)

**Worker self-serve and admin Document Intelligence** both use this same `POST /process` endpoint. Name match is honorific-aware (Mr/Mrs/Ms/… stripped) on both sides; send the worker’s real `worker_display_name`. Admin adds optional `caller_role` / `caller_user_id` (logging only). See [Admin via host proxy](contract.md#admin-via-host-proxy). Extract = Way 1; Enhance = Way 2 (`force` + `use_llm`).

**Pipeline (always):** download → OCR / PDF text → specialised extractor → optional LLM gap-fill → validate → compliance.

OCR results are kept. When `use_llm: true`, the LLM only fills **still-empty** fields (grounded in OCR text). It never overwrites specialised/OCR values and never sets compliance.

---

## Way 1 — OCR only (default, fast)

Use for normal onboarding and for the **baseline** in A/B tests.

```json
{
  "file_url": "https://res.cloudinary.com/<cloud>/…/doc.pdf",
  "external_document_id": "mongo-doc-id",
  "worker_id": "worker-id",
  "hinted_document_type": "insurance_policy",
  "expected_document_type": "insurance_policy",
  "worker_display_name": "Jane Doe",
  "compliance_profile": "aged_care",
  "force": false,
  "use_llm": false
}
```

| Field | Value | Notes |
|-------|--------|--------|
| `use_llm` | `false` or omit | Specialised extractors only |
| `force` | `false` | Cache OK for identical file hash |

**Expect:** no Groq call. Field `source` like `ocr`, `pdf_text`, `local_gapfill`, `discovery`.

---

## Way 2 — OCR + LLM gap-fill (opt-in)

Use when you want AI to fill gaps after OCR on **any** document type (CV, insurance, WWCC, licence, …).

Server: `ENABLE_LOCAL_LLM=true` + valid `GROQ_API_KEY`.  
Default eligibility: `LLM_ELIGIBLE_DOCUMENT_TYPES=*` (all types).

```json
{
  "file_url": "https://res.cloudinary.com/<cloud>/…/insurance.pdf",
  "external_document_id": "mongo-doc-id",
  "worker_id": "worker-id",
  "hinted_document_type": "insurance_policy",
  "expected_document_type": "insurance_policy",
  "worker_display_name": "Jane Doe",
  "compliance_profile": "aged_care",
  "force": true,
  "use_llm": true,
  "use_llm_rag": true
}
```

| Field | Value | Notes |
|-------|--------|--------|
| `use_llm` | `true` | Opt into LLM after OCR + specialised extractors |
| `use_llm_rag` | `true` / `false` / omit | Few-shot RAG; omit = server `ENABLE_LLM_RAG` |
| `force` | **`true` recommended** | Bypass cache so you don’t get a stale OCR-only result |

### Why `force: true`?

Cache keys separate `use_llm` true vs false, but after changing server LLM settings (model, eligibility) or when A/B-ing the same file, always send `"force": true` so the run is fresh.

### What you get back

- OCR-filled fields keep their original `source` (`ocr` / `pdf_text` / …).
- LLM-filled gaps use `source: "groq"` (or `local_llm`).
- `extras.llm_assist` summarises what happened (no PII).
- `extras.llm_ocr_filled_keys` lists keys OCR already had (LLM was told not to touch them).
- Compliance / `needs_review` still come from validators — LLM does not “pass” a doc.

### Best-practice AI pipeline (no hallucination)

```text
OCR / specialised extractors  →  fill what is labelled on the page
        ↓ (empty gaps only)
LLM gap-fill + scrubbed RAG     →  grounded evidence_quote required
        ↓
Validators / compliance         →  LLM never “passes” a document
        ↓
UI                              →  badge by fields[*].source; review AI keys
```

Rules the API already enforces:

1. LLM **never overwrites** OCR-filled values.
2. Candidates must be **grounded** in this document’s OCR (`evidence_quote` + value present).
3. RAG few-shot is **scrubbed** (IDs/emails/phones redacted; example field values = `<REDACTED>`) so the model cannot copy neighbour documents.
4. Embeddings match **document structure** (labels/words), not specific policy/licence numbers.

### `extras.llm_assist` (UI-safe)

```json
{
  "requested": true,
  "invoked": true,
  "provider": "groq",
  "stack": "langchain_groq",
  "model": "openai/gpt-oss-20b",
  "rag_examples": 3,
  "accepted_fields": ["policy_number", "cover_type"],
  "rejected_fields": [],
  "missing_before": ["policy_number", "cover_type", "expiry_date"],
  "ocr_kept_fields": ["full_name", "expiry_date"],
  "pipeline": ["ocr", "llm_gapfill", "rag_fewshot"],
  "skipped_reason": null,
  "error_detail": null,
  "user_hint": "AI suggested additional fields from the document text — please review before confirming.",
  "ui": {
    "show_ai_badge": true,
    "review_ai_fields": ["policy_number", "cover_type"],
    "ocr_first": true,
    "llm_overwrites_ocr": false,
    "rag_values_redacted": true
  }
}
```

**UI binding**

| UI need | Use |
|---------|-----|
| OCR vs AI badge per field | `fields[key].source` (`ocr`/`pdf_text` vs `groq`/`local_llm`) |
| Banner “AI filled N fields” | `extras.llm_assist.accepted_fields` + `user_hint` |
| Highlight for review | `extras.llm_assist.ui.review_ai_fields` |
| Hide AI chrome when OCR-only | `use_llm: false` or `invoked: false` |

| `skipped_reason` | Meaning |
|------------------|---------|
| `request_use_llm_false` | Way 1 — caller sent `use_llm: false` |
| `env_disabled` | Server `ENABLE_LOCAL_LLM=false` |
| `ineligible_document_type` | Type blocked by `LLM_ELIGIBLE_DOCUMENT_TYPES` (only if not `*`) |
| `no_empty_fields` | OCR already filled every schema field |
| `model_not_found` / `busy` / `timeout` / `unavailable` | Soft-fail; OCR result still returned |

Lean terminal banner shows the same OCR → LLM → FINAL story.

---

## Insurance example (copy-paste)

```http
POST /api/v1/documents/process
Content-Type: application/json
X-API-Key: <INTERNAL_API_KEY>
```

```json
{
  "file_url": "https://res.cloudinary.com/<cloud>/image/upload/v1/worker-docs/insurance.pdf",
  "hinted_document_type": "insurance_policy",
  "expected_document_type": "insurance_policy",
  "worker_display_name": "Jane Doe",
  "force": true,
  "use_llm": true
}
```

Expect lean log roughly:

```text
▶ PROCESS  type=insurance_policy  use_llm=true  force=true
── OCR ──  fields found=… missing=…
── LLM ──  provider=groq  filled=…  (or skipped reason=no_empty_fields)
── FINAL ── status=…  compliance=…
```

If LLM is skipped with `no_empty_fields`, OCR already filled the schema — review `warnings` (`EXPIRED`, `NAME_MISMATCH`, …) separately; LLM does not rewrite bad filled values.

---

## A/B the same document

```ts
// 1) Baseline OCR
await processDocument(OCR_URL, OCR_KEY, {
  file_url,
  hinted_document_type: "insurance_policy",
  use_llm: false,
  force: true,
});

// 2) OCR + LLM
await processDocument(OCR_URL, OCR_KEY, {
  file_url,
  hinted_document_type: "insurance_policy",
  use_llm: true,
  use_llm_rag: true,
  force: true,
});
```

Compare `fields`, `source`, `extras.llm_assist`, and total time.

---

## TypeScript helper

```ts
type ProcessBody = {
  file_url: string;
  hinted_document_type?: string;
  expected_document_type?: string;
  worker_display_name?: string;
  external_document_id?: string;
  worker_id?: string;
  target_fields?: string[];
  compliance_profile?: string;
  /** true = skip result cache (use for A/B and after LLM config changes) */
  force?: boolean;
  /** false = OCR only (default); true = OCR kept + LLM gap-fill */
  use_llm?: boolean;
  use_llm_rag?: boolean | null;
};

async function processDocument(
  baseUrl: string,
  apiKey: string,
  body: ProcessBody,
) {
  const res = await fetch(`${baseUrl}/api/v1/documents/process`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": apiKey,
    },
    body: JSON.stringify({
      use_llm: false,
      force: false,
      ...body,
    }),
  });
  if (!res.ok) throw new Error(`OCR process failed: ${res.status}`);
  return res.json();
}
```

---

## Production: known vs unseen document types

### 1) Known cert row (host already knows the type)

Send the host type every time. OCR specialised extractors stay authoritative; LLM only fills empties.

```json
{
  "file_url": "https://…/policy.pdf",
  "expected_document_type": "insurance_policy",
  "hinted_document_type": "insurance_policy",
  "worker_display_name": "Jane Doe",
  "target_fields": ["fullName", "policyNumber", "expiryDate"],
  "force": false,
  "use_llm": false
}
```

Production default: `use_llm: false`, `force: false` (cache OK).  
Optional review button: `"use_llm": true, "force": true`.

### 2) Unseen / unknown type (no cert row, or classifier unsure)

Omit the hint, or send `"hinted_document_type": "unknown"`. Prefer LLM for gap-fill.

```json
{
  "file_url": "https://…/mystery.pdf",
  "worker_display_name": "Jane Doe",
  "force": true,
  "use_llm": true
}
```

Pipeline: discovery essentials → optional LLM on the `unknown` field schema → always `extraction_status: needs_review`.  
Read `top_candidate_types` and `extras.extraction_context` so the UI can ask the user to confirm the type.

### 3) How to read the response (consistent)

| Field | Use it for |
|-------|------------|
| `document_type` | Final type used for extraction |
| `classification_confidence` | How sure the classifier was |
| `top_candidate_types` | UI picker when type is wrong/unknown |
| `extraction_status` | `completed` \| `needs_review` \| `failed` |
| `fields.*.source` | `ocr` / `pdf_text` / `groq` / … — badge AI fills |
| `warnings` / `issues` | Show `issues[].user_message` to humans |
| `compliance` | Pass/fail checks — LLM never sets this |
| `extras.llm_assist` | Whether LLM ran, accepted/rejected keys, `user_hint` |
| `extras.extraction_context` | Stable mode + type story for the UI |

`extras.extraction_context` shape:

```json
{
  "mode": "ocr_only | ocr_plus_llm | ocr_plus_llm_skipped",
  "document_type": "insurance_policy",
  "hinted_document_type": "insurance_policy",
  "classified_document_type": "insurance_policy",
  "classification_confidence": 0.91,
  "type_source": "host_hint | classifier | unknown | resolved",
  "unseen_document": false,
  "top_candidate_types": ["insurance_policy", "liability_insurance"],
  "use_llm_requested": true,
  "llm_invoked": true,
  "llm_skipped_reason": null,
  "reasoning": "…"
}
```

### 4) Production defaults (best practice)

| Situation | `use_llm` | `force` | Hint |
|-----------|-----------|---------|------|
| Normal known upload | `false` | `false` | Always send `expected_document_type` |
| User clicked “Enhance with AI” | `true` | `true` | Same hint |
| Unseen / unknown upload | `true` | `true` | Omit or `unknown` |
| A/B latency test | false then true | `true` both | Same file URL |
| Re-process after model/config change | as needed | `true` | Same hint |

Rules that stay true in production:

1. OCR always runs first; LLM never overwrites filled values.  
2. LLM never decides compliance or auto-`completed` for unknown.  
3. Unknown / unsupported types always land in `needs_review`.  
4. Cache is fine for identical hashes — use `force: true` when comparing LLM on/off or after server LLM config changes.  
5. Never put `GROQ_API_KEY` in the browser.

### 5) Frontend helper (production-oriented)

```ts
function processBodyForUpload(opts: {
  file_url: string;
  expected_document_type?: string | null;
  worker_display_name?: string;
  target_fields?: string[];
  enhanceWithAi?: boolean;
}): ProcessBody {
  const known = Boolean(opts.expected_document_type);
  const enhance = Boolean(opts.enhanceWithAi);
  const unseen = !known;
  return {
    file_url: opts.file_url,
    expected_document_type: opts.expected_document_type ?? undefined,
    hinted_document_type: opts.expected_document_type ?? undefined,
    worker_display_name: opts.worker_display_name,
    target_fields: opts.target_fields,
    // Known docs: OCR-fast by default. Unseen or explicit enhance: LLM + no cache.
    use_llm: enhance || unseen,
    force: enhance || unseen,
  };
}
```

---

## UI recommendations

1. Default production calls to `use_llm: false` for **known** types; use the helper above for unseen.  
2. Badge fields where `source` is `groq` / `local_llm` as “AI-suggested — confirm”.  
3. Show `issues[].user_message` / `extras.llm_assist.user_hint` in the review UI.  
4. If `extras.extraction_context.unseen_document`, show a type picker from `top_candidate_types`.  
5. Treat `compliance=fail` / `needs_review` from validators independently of whether LLM ran.  
6. Never put `GROQ_API_KEY` in the browser.

---

## Paste brief for Node / Mongo / frontend agent

Use this when building the host `POST /api/v1/documents/process` body from Mongo worker + certification docs.

### Endpoint

- **URL (dev):** `POST http://127.0.0.1:8001/api/v1/documents/process`
- **Auth:** `X-API-Key: <INTERNAL_API_KEY>` (server-side Node only — never from the browser with the OCR key if you can proxy)

### Map Mongo → request (required for correct validations)

| Mongo / Node source | Send as | Why |
|---------------------|---------|-----|
| Cloudinary secure URL of the upload | `file_url` | Required |
| Worker document `_id` | `external_document_id` | Traceability / idempotency |
| Worker `_id` | `worker_id` | Traceability |
| Worker legal/display name (`firstName` + `lastName`, or `displayName`) | **`worker_display_name`** | Enables **`NAME_MISMATCH`** vs extracted `full_name` |
| CertificationType OCR slug / expected type | `expected_document_type` **and** `hinted_document_type` | Locks specialised extractor (e.g. `insurance_policy`) |
| CertificationType.name (human label) | `certification_type_name` | Alias fallback if slug missing |
| Worker residency enum | `residency_status` | Host pack / projection context |
| Cert `requiredFields` (Mongo camelCase keys) | `target_fields` | Response `fields` use host keys; internals in `extras.fields_internal` |
| MIME if known | `mime_type` or `file_type_hint` | Optional |
| Aged care pack | `compliance_profile`: `"aged_care"` | Default compliance rules |

**Critical:** If you omit `worker_display_name` / `worker_registered_name`, name match is skipped — you will **not** get a reliable `NAME_MISMATCH` check. Always send the worker’s registered name from Mongo (worker onboarding and admin Extract alike). Titles on the document (`Mr`/`Mrs`) are stripped before scoring; unrelated registered vs document names still fail (score ~0).

### Best-practice body (known insurance cert)

```json
{
  "file_url": "https://res.cloudinary.com/<cloud>/…/insurance.pdf",
  "external_document_id": "<mongo WorkerDocument._id>",
  "worker_id": "<mongo Worker._id>",
  "expected_document_type": "insurance_policy",
  "hinted_document_type": "insurance_policy",
  "certification_type_name": "Insurance Policy",
  "worker_display_name": "Grace Kalui",
  "residency_status": "Citizen",
  "target_fields": ["number", "issuer", "issuedDate", "expiryDate", "insuranceType"],
  "compliance_profile": "aged_care",
  "force": false,
  "use_llm": false,
  "use_llm_rag": null
}
```

Use Mongo `requiredFields` camelCase keys that match the OCR host map (insurance: `number`→policy number, `insuranceType`→cover, `issuedDate`/`expiryDate`, `issuer`). Name match still uses internal `full_name` vs `worker_display_name` even if `fullName` is not in `target_fields`.

### When to flip LLM flags

| UI / situation | `use_llm` | `use_llm_rag` | `force` |
|----------------|-----------|---------------|---------|
| Normal upload (known type) | `false` | omit / `null` | `false` |
| User taps “Enhance with AI” | `true` | `true` | `true` |
| No cert type / unseen upload | `true` | `true` | `true` |
| Re-process after OCR/LLM config change | as needed | as needed | `true` |

### What Node should do with the response

1. Persist `document_id`, `extraction_status`, `document_type`, `fields`, `warnings`, `compliance`, `extras.llm_assist`, `extras.extraction_context`.  
2. Show humans `issues[].user_message` (not raw warning codes).  
3. If `warnings` include `NAME_MISMATCH` → show side-by-side: Mongo worker name vs `fields.fullName` / `fields.full_name`.  
4. If `source` is `groq` / `local_llm` → badge “AI suggested — confirm”.  
5. On reviewer confirm, `PATCH /api/v1/documents/{document_id}/fields` with corrected values (feeds eval / optional RAG learn).  
6. Never auto-approve when `extraction_status` is `needs_review` or `compliance.overall` is `fail`.

### TypeScript builder (Node)

```ts
type MongoWorker = { _id: string; displayName?: string; firstName?: string; lastName?: string; residencyStatus?: string };
type MongoCertDoc = {
  _id: string;
  fileUrl: string;
  expectedDocumentType?: string; // OCR slug
  certificationTypeName?: string;
  requiredFields?: string[]; // camelCase
};

function workerDisplayName(w: MongoWorker): string {
  return (
    w.displayName?.trim() ||
    [w.firstName, w.lastName].filter(Boolean).join(" ").trim()
  );
}

export function buildOcrProcessBody(
  worker: MongoWorker,
  doc: MongoCertDoc,
  opts?: { enhanceWithAi?: boolean; force?: boolean },
) {
  const known = Boolean(doc.expectedDocumentType);
  const enhance = Boolean(opts?.enhanceWithAi);
  const unseen = !known;
  return {
    file_url: doc.fileUrl,
    external_document_id: doc._id,
    worker_id: worker._id,
    expected_document_type: doc.expectedDocumentType,
    hinted_document_type: doc.expectedDocumentType,
    certification_type_name: doc.certificationTypeName,
    worker_display_name: workerDisplayName(worker), // REQUIRED for NAME_MISMATCH
    residency_status: worker.residencyStatus,
    target_fields: doc.requiredFields,
    compliance_profile: "aged_care",
    use_llm: enhance || unseen,
    use_llm_rag: enhance || unseen ? true : null,
    force: Boolean(opts?.force) || enhance || unseen,
  };
}
```

---

## Related docs

- Unseen + RAG ladder (Phases 1–5): [`UNSEEN_LLM_RAG_ROADMAP.md`](UNSEEN_LLM_RAG_ROADMAP.md)  
- Optional fine-tune: [`LLM_FINETUNE.md`](LLM_FINETUNE.md)  
- API contract: [`contract.md`](contract.md)  
- LLM ops / env: [`LOCAL_LLM_RUNBOOK.md`](LOCAL_LLM_RUNBOOK.md)  
- Host Mongo fields: [`AECUSCARE_TRAINING_CONTRACT.md`](AECUSCARE_TRAINING_CONTRACT.md)
