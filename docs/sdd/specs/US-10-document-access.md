# US-10 — Document access and integrity

Status: implemented
Cafés: ☕☕ (behaviors 2 · files 1 · authz 1 = 4)

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Identifies its trip and moment | Document metadata and PDF carry trip id/name, `tripVersion`, `generatedAt` and `snapshotHash`. |
| B2 | Immutable | Editing the itinerary (any mutation) after generation leaves the stored document and file byte-identical. |
| B3 | Authorized download | `GET /documents/{id}/download` (viewer+) returns the PDF (`application/pdf`, attachment, `nosniff`) only when `ready`; not ready → 409 `DOCUMENT_NOT_READY`. |
| B4 | Non-participants | Outsiders 404 for list/status/download; a document id of another trip under my trip id → 404. |
| B5 | Integrity check | Download verifies size and SHA-256 against the record; missing/mismatched file → `409 DOCUMENT_FILE_INVALID`, the document becomes `failed` (`FILE_MISSING`/`FILE_CORRUPT`) and is **never served**. |
| B6 | Recovery | Retry regenerates the file from the stored snapshot; the new file passes verification. |
| B7 | Path safety | The file path is built only from the server's UUID; no user value reaches the filesystem. |

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Identifies trip info and point in time | B1 | `tests/test_us10_document_access.py` | DONE |
| Later edits don't alter documents | B2 | same | DONE |
| Participants download, non-participants cannot | B3, B4 | same | DONE |
| Detect/recover stored-file mismatches | B5, B6 | same | DONE |
| Interrupted ops don't leave inaccessible/falsely ready | B5 | same | DONE |
