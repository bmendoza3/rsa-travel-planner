# US-07 / US-08 — Booking with current terms; recovery from uncertain outcomes (parent index)

Status: approved (index)
Cafés: ☕☕☕☕☕ (9) → **split**. Parent keeps intent, invariants and traceability.
PRD source: docs/assignment/prd.md#us-07, #us-08

## Slices
| Slice | Scope | Cafés |
|-------|-------|-------|
| US-07c-booking-review | read-only review of current terms per itinerary item | ☕☕ |
| US-07d-checkout | explicit checkout; intent persisted before the provider call; definitive outcomes; confirmation of changed terms; read APIs; item-removal guard | ☕☕☕ |
| US-08a-retry-unknown | bounded retries with the same key; local `unknown` | ☕☕☕ |
| US-08b-reconcile | reconcile `unknown`/`pending` via `GET /bookings/by-reference` (manual endpoint) | ☕☕ |
| US-08c-reconcile-job | periodic worker over the Postgres queue interface | ☕☕ |

## Cross-slice invariants (state machine)
- Local statuses: `submitting` (intent persisted, provider not yet answered), `pending`, `confirmed`, `failed`, `unknown` (local only). `failed` carries a `failureCode` (provider `failure.code` or local: `OFFER_CHANGED`, `OFFER_UNAVAILABLE`, `OFFER_NOT_FOUND`, `RATE_LIMITED`, `REQUEST_REJECTED`).
- At most one **active** booking per itinerary item (`submitting|pending|confirmed|unknown`); enforced by a partial unique index, so double clicks cannot double-book.
- `clientReference` and `Idempotency-Key` are generated **and persisted before** the first provider call and reused on every retry of the same intent. A new intent (user re-confirms) gets new ones.
- `confirmed` is terminal and never downgraded by a later failure/timeout; `unknown` is never shown or counted as success; `failed` is terminal.
- The accepted offer/price stored on a booking is the provider's snapshot from the booking response (price retained even if the quote later changes).
- Authorization: `book` capability (editor+) for review/checkout/refresh; `view` for reading booking state. Non-members 404.
- Real payments, rollback, cancellation, refunds: out of scope (stated in the API docs and UI).

## Traceability
| PRD criterion | Slice | Status |
|---------------|-------|--------|
| Booking requires an explicit user action | 07d | DONE |
| Price/availability checked before confirm | 07c, 07d | DONE |
| Changed price/option requires confirmation of new terms | 07d | DONE |
| Unavailable option cannot be presented as booked | 07d | DONE |
| Booking retains accepted offer and price | 07d | DONE |
| pending/confirmed/failed/unknown distinguished | 07d, 08a | PARTIAL (07d: unknown on indefinite outcome) |
| Retry does not duplicate | 08a | NOT DONE |
| Reconcile unknown outcome via contract | 08b, 08c | NOT DONE |
| Failed vs unresolved distinguishable | 07d, 08a | NOT DONE |
| Partial success explained with next steps | 07d | DONE |
| Interrupted operations never erase confirmed / fake success | 08a, 08b | NOT DONE |
