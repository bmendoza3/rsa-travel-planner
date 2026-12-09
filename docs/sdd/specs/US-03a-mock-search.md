# US-03a — Provider mock: search

Status: implemented
Cafés (complexity): ☕☕ planned (4 pts) → ☕☕ actual (4 pts; no gap)
Parent / slice: slice of US-03
PRD source: docs/assignment/prd.md#us-03 · contract: `contracts/provider/openAPI.json` (`POST /v1/offers/search`)

## Intent
A standalone HTTP mock that implements the contract's search operation over multiple logical suppliers, with reproducible failures, so the application can be built and tested against the public contract only.

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 2 | 12 behaviors |
| Channels | 0 | one HTTP surface |
| State & concurrency | 0 | static fixtures; fault config is in-memory |
| External integration & failures | 1 | simulated supplier failures |
| Data migration | 0 | none |
| Security surface | 1 | bearer auth, input validation |
| **Total → cafés** | 4 → ☕☕ | one slice |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Auth required | Missing, malformed or non-demo `Authorization: Bearer` → 401 `Error` with `requestId`. Accepted tokens start with `travel-demo-token`; the full token identifies the caller (so `travel-demo-token-other` is a different caller). |
| B2 | Request validation | Missing required field, `startsOn > endsOn`, `travelers` outside 1–20, transport without `origin`, unknown `category`, unknown `providerId` → 400 `Error`. |
| B3 | Case-insensitive matching | `LISBON`/`lisbon` (and origin likewise) return the same offers. |
| B4 | Party and window fit | Every returned offer has `travelers` equal to the request, and `startsAt`/`endsAt` inside the inclusive destination-local date window. |
| B5 | Total pricing | `price.amount` is a decimal string, `currency` is `USD`, and is the total for all travelers (fixtures defined per-party; never re-multiplied). |
| B6 | Supplier selection | Omitted `providerId` queries every supplier supporting the category; supplied `providerId` queries only that one. |
| B7 | Partial results | When ≥1 queried supplier fails and ≥1 succeeds → 200, `partial=true`, one `SupplierWarning` per failed supplier, offers from the healthy ones. |
| B8 | Total failure | All queried suppliers fail → 503; single supplier rate-limited → 429. |
| B9 | Empty result | Valid search with no matches → 200, `partial=false`, `offers=[]`, `warnings=[]`. |
| B10 | Offer completeness | Each offer has all required fields (`id`, `providerId`, `category`, `title`, `description`, `destination`, `startsAt`, `endsAt`, `travelers`, `price`, `revision`, `available`, `validUntil`), plus `origin` for transport and `restrictions` where defined; some fixtures are `available=false`. |
| B11 | Controllable clock + future fixtures | Fixture dates derive from a configurable "today" (env / documented), so all dates are in the future and validity scenarios are reproducible. `validUntil` is after the clock. `searchedAt` = clock now. |
| B12 | Deterministic fault injection (outside the public contract) | A control interface (separate path prefix, documented, not used by the application) sets per-supplier modes `ok \| unavailable \| timeout \| rate_limited \| slow(delayMs)` (the first three failing modes map to warning codes `PROVIDER_UNAVAILABLE`, `PROVIDER_TIMEOUT`, `RATE_LIMITED`) and resets them. Routes: `PUT /_control/suppliers/{providerId}`, `POST /_control/reset`; bearer required; 404 unless `MOCK_CONTROL_ENABLED=true`; same input + same mode ⇒ same output. |

## Failure modes & guarantees
- Supplier failure never poisons other suppliers' results (B7). Total failure is explicit (B8). Empty is never confused with failure (B9).
- Search holds no inventory and promises no price (offers carry `revision` + `validUntil`; guarantee applies only at booking, a later slice).
- Guarantee limit: fixtures cover 3 destinations and 2 suppliers per category; no real-world coverage.

## Interfaces touched
- `POST /v1/offers/search` (contract). Control: `POST /_control/...` (not part of the contract; app must never call it).
- No DB in this slice (static fixtures). Persistence arrives with bookings.

## Security (from docs/sdd/security.md)
| Threat (OWASP ref) | Control | Test |
|--------------------|---------|------|
| API2 broken auth | bearer required on every contract route | B1 tests |
| API3/API10 input abuse | strict request schema, reject unknown values, length caps from contract | B2 tests incl. oversize strings |
| API4 resource consumption | `slow` mode bounded; request body size cap | test oversize body → 413/400 |
| API8 misconfig | control routes disabled unless `MOCK_CONTROL_ENABLED=true`; errors uniform with `requestId`, no stack traces | test control off by default; error shape |

## Assumptions / Ambiguities
- Contract says "document fixture location names": 3 destinations (Lisbon, Barcelona, Santiago) and origins (Madrid, Lisbon, Santiago).
- Suppliers: transport `skyline-air`, `rail-iberia`; accommodation `staywell`, `urban-stays`; activity `localtours`, `adventura`.
- "Destination-local calendar date" is modeled as plain dates (no timezone arithmetic); offers expose ISO datetimes with offset. Simplification documented, not hidden.
- Token identity is the demo bearer value; no issuance.
- A `providerId` that exists but does not support the requested category → 400 (contract only specifies unknown supplier → 400).
- Unknown destination/origin, same origin and destination, or accommodation with `startsOn == endsOn` (zero nights) → valid search, empty result.
- Offers dated on or before the clock's today are never returned (all offers are in the future).
- Unknown extra request fields are ignored (read-only search; no mass-assignment surface).
- Fixture pricing rules (documented for tests): transport = per-seat fare × travelers; accommodation = nightly rate × nights × ceil(travelers/2) rooms; activity = per-person price × travelers.

## Test plan
- Deterministic: pytest + httpx against the running mock app (real HTTP stack, no mocking of our code): B1–B12.
- Conformance: schemathesis against the mock using `contracts/provider/openAPI.json` (schema-level only; business rules are covered by the tests above).
- No model-backed tests.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
| Shows price, currency, schedule, availability, restrictions | B4, B5, B10 | `test_b4_*`, `test_b5_*`, `test_b10_*` | DONE |
| Complete / partial / empty / failed distinguishable | B7, B8, B9 | `test_b7_*`, `test_b8_*`, `test_b9_*` | DONE |
| Results stay useful when a supplier fails | B7 | `test_b7_partial_when_one_supplier_fails` | DONE |
| Offers not guaranteed prices (contract side) | B10, B11 | `test_b10_*`, `test_b11_*` (revision + validUntil) | DONE |
| Freshness | B11 (`searchedAt`) | `test_b11_searched_at_and_validity_follow_clock` | DONE |

## Outcome notes
- Contract conformance (`tests/test_contract_conformance.py`, schemathesis against the unchanged contract over real HTTP) found three defects in the first implementation: explicit `null` accepted for optional fields, any non-empty bearer accepted, and 405 without `Allow`. Fixed test-first (red shown, then green).
- Schemathesis `positive_data_acceptance` is excluded deliberately: the contract rejects some schema-valid requests (unknown/mismatched `providerId`, transport without `origin`); those rules are tested in `test_search.py` (B2).
- Oversized bodies return 400 (not 413) because the contract documents no 413.
- Date window limited to 90 days (our addition, API4 resource consumption); documented here, not in the contract.
