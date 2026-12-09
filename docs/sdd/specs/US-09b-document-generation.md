# US-09b — Trip document generation (async, snapshot-based)

Status: implemented
Cafés: ☕☕☕ (behaviors 2 · state/concurrency 2 · files 1 · migration 1 = 6)
PRD: US-09

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Request | `POST /api/trips/{id}/documents` (editor+) → 202 with a document `{id, status:"queued", tripVersion, requestedAt}`; the request returns immediately. |
| B2 | Frozen snapshot | At request time the server stores a JSON snapshot (trip, itinerary items, budget lines/totals, booking statuses, `generatedAt` from the app clock, `tripVersion`). Rendering reads **only the snapshot**; later edits do not alter an existing document. |
| B3 | Content | The PDF states the trip name/dates, "as of <timestamp> (trip version N)", itinerary with prices, estimate vs confirmed totals vs budget, and booking statuses incl. unknown/pending explanations, plus a quotes-are-not-guarantees note. |
| B4 | Status lifecycle | `queued` → `generating` → `ready` \| `failed`; `GET /documents/{id}` and `GET /documents` restore current state after reload/reconnect. |
| B5 | Ready means a complete file | `ready` is set only after the file is written atomically (temp file + rename), its SHA-256 and size recorded. |
| B6 | Repeated requests | A second request while one is active for the same `(trip, version)` returns the existing document (one job). A request after `ready` creates a new document (new snapshot). |
| B7 | Failure and retry | Render errors retry (bounded); after exhaustion `failed` with `errorCode`; `POST /documents/{id}/retry` (editor+) re-queues the **same snapshot** (only from `failed`, else 409). |
| B8 | Interruption | A worker crash mid-generation never shows `ready` (still `generating`); lease expiry makes the job run again and complete. Re-running overwrites safely. |
| B9 | Permissions | Request/retry editor+; read statuses viewer+; outsider 404. |
| B10 | Input safety | Text in snapshots is escaped for the PDF (no markup injection); file name is server-generated (never user text). |

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Contains itinerary, costs, booking statuses | B2, B3 | `tests/test_us09b_documents.py` | DONE |
| User sees waiting/in progress/complete/failed | B4 | same | DONE |
| Reload restores state | B4 | same | DONE |
| Interruptions/repeats never leave incomplete file ready | B5, B6, B8 | same | DONE |
| Recover or retry a failed generation | B7 | same | DONE |
