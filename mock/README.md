# Provider mock

Implements the frozen contract `contracts/provider/openAPI.json` (search, offer lookup, bookings with
idempotency). Bookings persist in SQLite (`MOCK_DB_PATH`). The application talks to it **only over the
public contract**; it never touches the mock's database or `/_control/*`.

## Sample data

Deterministic fixtures in `src/mock_provider/fixtures.py`: four origins, two suppliers per category
(accommodation, transport, activity). Behavior is specified in `docs/sdd/specs/US-03a-mock-search.md`,
`US-07a-mock-offer-lookup.md`, `US-07b-mock-bookings.md`.

## Reproduce failure behavior

Set `MOCK_CONTROL_ENABLED=true` (off by default) and `MOCK_NOW=<ISO-8601>` to freeze the clock.

| Call | Effect |
|------|--------|
| `PUT /_control/suppliers/{providerId}` `{"mode": "ok\|unavailable\|timeout\|rate_limited\|slow"}` | per-supplier search behavior (partial results) |
| `PUT /_control/offers/{offerId}` | change an offer's price/availability (OFFER_CHANGED / OFFER_UNAVAILABLE) |
| `PUT /_control/bookings` `{"behavior": "ok\|lose_response\|unavailable\|rate_limited", "outcome": "confirmed\|pending\|failed", "delayMs": 0}` | booking creation behavior (`lose_response` = provider records it but the caller sees a failure) |
| `PUT /_control/reads` `{"behavior": "ok\|unavailable\|rate_limited"}` | behavior of booking lookups |
| `POST /_control/bookings/resolve` `{"outcome": "confirmed\|failed"}` | settle a `pending` booking |
| `POST /_control/clock` | move the mock clock |

Tests: `cd mock && uv run pytest` (117, including schemathesis conformance against the unchanged contract).
