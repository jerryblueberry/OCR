# AecusCare OCR: Phase 2 — Generalise, Speed Up and Harden

See the product guide in chat / Notion. This repo implements milestones **P2-A** then **P2-B** first.

## P2-A checklist
- [x] Silence httpx/httpcore URL logging; log host + short hash only
- [x] Per-stage timings (download, inspect, text, classify, extract, validate, persist, total)
- [x] Warning codes + field found/missing/low_confidence counts (no values)
- [x] Status enum frozen as lower-case in API (`completed` | `needs_review` | `failed`)
- [x] Reject request paths with control characters
- [x] sha256 result cache + `force=true`

## P2-B checklist
- [x] Type-agnostic `ocr_region` API
- [x] Registry-driven recovery engine
- [x] Remove licence-specific calls from the OCR layer

## P2-E checklist (smart / unknown)
- [x] Universal discovery extractor (dates+roles, names, IDs, contacts)
- [x] `top_candidate_types` on every classify/response
- [x] Gap-fill known types from discovery (no overwrite)
- [x] `unknown` type returns essentials + `extras` + `needs_review`
