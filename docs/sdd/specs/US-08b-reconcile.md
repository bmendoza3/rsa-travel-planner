# US-08b — Reconcile uncertain bookings with the provider

Status: implemented
Cafés: ☕☕ (behaviors 2 · provider failures 2 · authz 1 = 5 → ☕☕☕ bounded; background job is US-08c)
Parent: US-07-08-bookings.md

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Refresh endpoint | `POST /api/trips/{id}/bookings/{bid}/refresh` (editor+) reconciles `unknown`, `pending` and stuck `submitting` bookings; terminal bookings (`confirmed`, `failed`) are returned unchanged **without any provider call**. |
| B2 | Lookup by reference | Uses `GET /bookings/by-reference/{ourReference}`. Found → local status/failure/accepted offer follow the provider (`confirmed`, `failed`, still `pending`). |
| B3 | Never downgrade | A `confirmed` booking is never changed by a refresh or a later provider error. |
| B4 | Not visible → safe resubmit | If the provider has no record, the **same intent** (same key and reference) is resubmitted: idempotency makes this safe; if the quote changed meanwhile the outcome is `terms_changed` (failed, nothing created), never a silent price change. |
| B5 | Provider down during refresh | Booking stays as is; response says `provider_unavailable`; nothing is invented. |
| B6 | Mismatched record ignored | A provider record whose `clientReference` differs from ours is rejected (`bad_provider_response`); local state unchanged. |
| B7 | Response | `{booking, refresh:{result: unchanged|updated|resubmitted|provider_unavailable|bad_provider_response}, nextSteps}`. |
| B8 | Permissions | viewer 403, outsider 404, booking of another trip 404. |

## Assumption
`404` from the provider means "no visible record at lookup time" (contract), not "definitely not booked"; therefore it never marks a booking failed by itself.

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Reconcile unknown using the provider contract | B1–B4 | `tests/test_us08_recovery.py` | DONE |
| Interrupted ops never erase confirmed / fake success | B3, B5, B6 | same | DONE |
| Failed vs unresolved distinguishable | B2, B7 | same | DONE |
