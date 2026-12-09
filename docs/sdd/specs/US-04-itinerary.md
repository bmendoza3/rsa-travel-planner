# US-04 — Build an itinerary

Status: implemented
Cafés (complexity): ☕☕☕ planned (6 pts) — concurrency conflict handling is its own slice (US-06)
Parent / slice: none (US-06 builds on the version mechanism introduced here)
PRD source: docs/assignment/prd.md#us-04--build-an-itinerary

## Intent
Editors add provider options to a shared itinerary, remove and arrange them, and see missing information, expired prices and schedule conflicts. What they select is snapshotted **server-side from the provider's current quote**, never from client-supplied prices.

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 2 | 12 behaviors |
| Channels | 0 | REST |
| State & concurrency | 1 | DB invariants + version bump (conflicts: US-06) |
| External integration & failures | 1 | provider lookup (`GET /offers/{id}`) |
| Data migration | 1 | `itinerary_items`, `trip_changes` |
| Security surface | 1 | authz matrix, id allowlist, price integrity |
| **Total → cafés** | 6 → ☕☕☕ | single slice |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Add item | Editor/organizer `POST /api/trips/{id}/itinerary/items {offerId}` with `If-Match` → 201; item holds the offer snapshot (title, schedule, `price`, `offerRevision`, `validUntil`, `available`, `restrictions`, `travelers`), is appended last, trip version +1, `ETag` returned. |
| B2 | Price integrity | The snapshot comes from the provider lookup; any client-supplied price/title/schedule is ignored. |
| B3 | Bad offers | Offer unknown to the provider → 422 `OFFER_NOT_FOUND`; unavailable → 409 `OFFER_UNAVAILABLE`; id outside the allowlist → 422 (provider not called); provider failure/timeout → 503 `PROVIDER_UNAVAILABLE`. Nothing is saved in any of these cases. |
| B4 | No duplicates | Adding an offer already in the itinerary → 409 `ALREADY_IN_ITINERARY`. |
| B5 | Remove | `DELETE …/items/{itemId}` with `If-Match` → 200; remaining positions stay contiguous; version +1; item of another trip → 404. |
| B6 | Reorder | `PUT …/itinerary/order {itemIds}` with `If-Match`; must be an exact permutation of current ids, else 422; positions persisted; version +1. |
| B7 | Persistence | After a new session/app instance the itinerary (items, order, snapshots) is unchanged. |
| B8 | Permissions | organizer/editor may mutate; viewer → 403; non-member → 404; every member may `GET` the itinerary. The shared capability matrix is extended with these endpoints. |
| B9 | Version precondition | Mutations require `If-Match: "<version>"`: missing → 428 `PRECONDITION_REQUIRED`; malformed → 400. (Mismatch handling: US-06.) |
| B10 | Issues | `GET …/itinerary` returns `issues[]` with `code`, `severity`, `message`, `itemIds`: `EXPIRED_PRICE` (item `validUntil` before now), `SCHEDULE_OVERLAP` (two non-accommodation items overlap in time), `ACCOMMODATION_OVERLAP`, `OUTSIDE_TRIP_DATES`, `MISSING_TRANSPORT`, `MISSING_ACCOMMODATION`. |
| B11 | Simplifications explained | The response carries `notes[]` stating the simplified rules (no travel-time modeling; times compared in UTC; accommodation may overlap other items; offers are quotes until booked). |
| B12 | Audit trail | Every mutation appends a `trip_changes` row (`version`, actor, action, summary) in the same transaction (used by US-06 and later by status events). |

## Failure modes & guarantees
- A mutation and its version bump + audit row are one transaction; a failure leaves nothing behind.
- Guarantee: item prices are exactly what the provider quoted at selection time and are kept as a snapshot (history stays meaningful when provider prices change).
- Limit: prices are not auto-refreshed on read; expiry is surfaced as an issue, and terms are re-checked at booking (US-07).

## Interfaces touched
`GET /api/trips/{id}/itinerary`, `POST …/itinerary/items`, `DELETE …/itinerary/items/{itemId}`, `PUT …/itinerary/order`; provider `GET /v1/offers/{offerId}`. Tables `itinerary_items` (deferrable unique `(trip_id, position)`), `trip_changes`.

## Security (from docs/sdd/security.md)
| Threat (OWASP ref) | Control | Test |
|--------------------|---------|------|
| API1/API5 | `require_trip_role("plan"/"view")`; item lookups scoped by trip id | B5, B8 |
| API3 mass assignment / price tampering | server-side snapshot; client fields ignored | B2 |
| API7 SSRF / path injection | offer id allowlist `^[A-Za-z0-9._-]{1,128}$` before building the provider URL | B3 |
| API10 | provider response validated against the contract | B3 |

## Assumptions / Ambiguities
- Travelers per item come from the offer (party size is part of the quote).
- "Missing information" = no transport or no accommodation in the plan; extendable.
- Offer identity for duplicate detection is the provider's offer id.

## Test plan
Pytest, real PostgreSQL, real mock process (with control interface for unavailable offers); injectable clock for expiry.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
| Selected options appear with schedules and costs | B1, B2, B7 | `test_b1_*`, `test_b2_*`, `test_b7_*` | DONE |
| Identifies missing info, expired prices, schedule conflicts | B10 | `test_b10_*` (5 tests) | DONE |
| Saved changes remain when reopened | B7 | `test_b7_itinerary_survives_restart` | DONE |
| Explains simplified scheduling/travel rules | B11 | `test_b11_*` | DONE |
