# US-07b — Provider mock: bookings (idempotent, persistent, scenario-controlled)

Status: implemented
Cafés (complexity): ☕☕☕ planned (6 pts)
Parent / slice: slice of US-07/US-08 (mock side)
Contract: `POST /v1/bookings`, `GET /v1/bookings/{bookingId}`, `GET /v1/bookings/by-reference/{clientReference}`

## Intent
Implement the provider's booking semantics exactly as the contract describes (atomic validation, idempotent replay, reference uniqueness, caller scoping, pending→terminal transitions, durability across restarts) plus a control interface to reproduce the hard cases: lost responses, pending outcomes, partial failures, provider outages.

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 2 | 16 behaviors |
| Channels | 0 | one HTTP surface (+ control) |
| State & concurrency | 2 | durable store, exactly-once under concurrency |
| External integration & failures | 1 | simulated provider faults |
| Data migration | 0 | embedded SQLite schema created on start |
| Security surface | 1 | caller scoping, input limits |
| **Total → cafés** | 6 → ☕☕☕ | single slice |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Auth | All booking routes require the demo bearer → else 401. |
| B2 | Validation | Missing/empty/>128 `Idempotency-Key`; missing or extra body fields; bad price format; non-JSON; over-long ids → 400; no booking is created. |
| B3 | Accept | Valid request → 201 `Booking{id, clientReference, offer(snapshot), status, createdAt, updatedAt}`; default outcome `confirmed`. `GET` by id and by reference return the same record. |
| B4 | Unknown offer | → 404; nothing created. |
| B5 | Changed terms | `expectedOfferRevision` or `expectedPrice` not matching the current offer (including a quote that expired and was refreshed) → 409 `OFFER_CHANGED`; nothing created. |
| B6 | Unavailable | Offer not available → 409 `OFFER_UNAVAILABLE` (checked before change detection); nothing created. |
| B7 | Idempotency | Same caller + key + semantically identical body (JSON key order irrelevant) → 200 with the same booking's **current** state, even if the quote changed or expired meanwhile; same key + different body → 409 `IDEMPOTENCY_CONFLICT`; N concurrent identical requests → exactly one 201, the rest 200, one booking. |
| B8 | Reference uniqueness | A new key with a `clientReference` already tied to an accepted request → 409 `REFERENCE_CONFLICT`; no second booking. |
| B9 | Caller scoping | Another caller (different bearer) cannot see the booking by id or reference (404) and may reuse the same key/reference independently. |
| B10 | Lookups | Unknown id/reference → 404; pending bookings are visible by reference. |
| B11 | Durability | Accepted bookings, references and idempotency records survive an application restart (same DB file). |
| B12 | Transitions | `pending` may become `confirmed` or `failed` (via control); terminal states never reverse (→ 409 from control); only `status`, `failure`, `updatedAt` change — `offer` snapshot, totals and `createdAt` are immutable; a failed accepted booking is replayed as failed (200). |
| B13 | Partial scenario | Outcome can be configured per supplier (e.g. `staywell` fails, `skyline-air` confirms). |
| B14 | Lost response | Behavior `lose_response(delayMs)`: the booking **is accepted and persisted**, but the response is delayed (a client with a shorter timeout never sees it). |
| B15 | Provider outage | Behavior `unavailable` → 503, `rate_limited` → 429 on create, creating nothing; read mode `unavailable`/`rate_limited` applies to GETs. |
| B16 | Reset | Control reset clears bookings and scenarios (a deliberate fixture reset); a normal restart does not. |

## Failure modes & guarantees
- Create is exactly-once per (caller, idempotency key) under concurrency (single critical section over the store).
- 400/401/429/503 never create a booking.
- Control interface is outside the public contract; the application never uses it.

## Security
Bearer on every route; caller identity = hash of the bearer (raw token not persisted); strict request model (`extra=forbid`), size caps; control routes off by default.

## Assumptions
- Quote validity is enforced through the revision (it embeds `validUntil`), so an expired-then-refreshed quote mismatches → `OFFER_CHANGED`.
- Control resolves pending bookings manually (`POST /_control/bookings/resolve`); no timers, for reproducibility.

## Traceability
| Contract rule | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
| Atomic revision/price/validity/availability check | B4–B6 | `mock/tests/test_bookings.py` (+ schemathesis conformance) | DONE |
| Idempotent replay incl. concurrency; conflicts | B7, B8 | `mock/tests/test_bookings.py` (+ schemathesis conformance) | DONE |
| Caller-scoped visibility | B9 | `mock/tests/test_bookings.py` (+ schemathesis conformance) | DONE |
| Persistence across restarts | B11 | `mock/tests/test_bookings.py` (+ schemathesis conformance) | DONE |
| Pending → confirmed/failed, immutability | B12 | `mock/tests/test_bookings.py` (+ schemathesis conformance) | DONE |
| Reproducible hard scenarios | B13–B15 | `mock/tests/test_bookings.py` (+ schemathesis conformance) | DONE |
