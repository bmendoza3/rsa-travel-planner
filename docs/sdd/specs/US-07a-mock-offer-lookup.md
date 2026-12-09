# US-07a — Provider mock: offer lookup, quote refresh and scenario controls

Status: implemented
Cafés (complexity): ☕☕ planned (4 pts)
Parent / slice: slice of US-07/US-08 (mock side); also used by US-04 (server-side snapshot of selected offers)
Contract: `GET /v1/offers/{offerId}`

## Intent
The application must never trust prices sent by a browser: when an editor selects an offer, and before booking, the backend asks the provider for the current quote. The mock must therefore support lookup, quote expiry/refresh with new revisions, and reproducible price/availability changes.

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 1 | 8 behaviors |
| Channels | 0 | one HTTP surface |
| State & concurrency | 1 | in-memory overrides + controllable clock |
| External integration & failures | 1 | simulated changes |
| Data migration | 0 | none |
| Security surface | 1 | bearer auth, id parsing |
| **Total → cafés** | 4 → ☕☕ | one slice |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Auth | No/invalid bearer → 401 `Error`. |
| B2 | Unknown or malformed id | Unknown, malformed or hostile ids (`x`, `../etc/passwd`, 500 chars) → 404 `NOT_FOUND`, never 500. |
| B3 | Same offer as search | For an id returned by search, `GET` returns the identical offer (same revision) at the same clock. |
| B4 | Revision semantics | Revision is stable while price, availability, schedule, party size and `validUntil` are unchanged, and changes when any of them changes. |
| B8 | Stable quote deadline | `validUntil` is the end of the current half-hour window plus 1 h (so a freshly issued quote is valid 30–60 min) and does not move while the window lasts; hence `revision` is stable between lookups until terms change or the deadline rolls over. Before this, `validUntil` slid (`now + 1 h` per call) and every lookup returned a new revision, so any real-clock booking was rejected as OFFER_CHANGED (found by running the UI; the tests used a frozen clock). |
| B5 | Quote refresh | After the clock passes `validUntil`, `GET` returns a future `validUntil` and a **new** revision (terms can still be quoted). |
| B6 | Started offers | If the offer's `startsAt` is not after the clock, `GET` returns it with `available=false` (200), not 404. |
| B7 | Scenario control: offer override | `PUT /_control/offers/{id} {price?, available?}` changes price/availability for lookup **and** search; revision changes accordingly; `reset` clears it. |
| B8 | Scenario control: clock | `POST /_control/clock {now}` moves the mock clock; `reset` restores the initial clock. Control routes are disabled unless `MOCK_CONTROL_ENABLED=true`, and require the bearer. |

## Failure modes & guarantees
- Lookup is read-only: no inventory hold, no booking created.
- Control interface is outside the public contract; the application never uses it.

## Security
Same bearer rule as search; id parsing is allowlist-based (`[a-z0-9.\-]` segments), no filesystem or eval; control routes off by default.

## Assumptions
- Offer ids are deterministic and self-describing (provider.category.…); the mock reconstructs the offer from the id and the controllable clock.
- Revision = short hash of the canonical quote fields (`r-<10 hex>`); this satisfies "changes whenever price, availability, schedule, party size or validity changes".

## Traceability
| PRD/contract criterion | Behavior(s) | Test(s) | Status |
|------------------------|-------------|---------|--------|
| GET /offers/{id} returns latest quote + availability | B1–B3, B6 | — | DONE (tests: mock/tests/test_offers.py) |
| Revision changes with price/availability/schedule/party/validity | B4, B5, B7 | — | DONE (tests: mock/tests/test_offers.py) |
| Expired quote refreshed with new revision | B5 | — | DONE (tests: mock/tests/test_offers.py) |
| Quote stable until it expires; booking after minutes accepted | B8 | — | DONE (tests: `test_b8_*` in test_offers.py, `test_b9_*` in test_bookings.py) |
| Reproducible change scenarios for booking tests | B7, B8 | — | DONE (tests: mock/tests/test_offers.py) |
