# US-03b — Backend provider client and search endpoint

Status: implemented
Cafés (complexity): ☕☕☕ planned (6 pts)
Parent / slice: slice of US-03
PRD source: docs/assignment/prd.md#us-03--search-and-compare-travel-options

## Intent
A trip participant (any role) searches the provider through our backend. The backend talks to the provider **only over the public contract**, bounds waiting time, validates what comes back, and tells the user whether the result is complete, partial, empty or failed — never presenting a quote as a booking or a guaranteed price.

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 2 | 13 behaviors |
| Channels | 1 | our REST + provider HTTP |
| State & concurrency | 0 | stateless; no inventory held |
| External integration & failures | 2 | partial, total failure, rate limit, timeout, malformed response |
| Data migration | 0 | none |
| Security surface | 1 | authz (all roles), untrusted provider data, no user data to provider |
| **Total → cafés** | 6 → ☕☕☕ | single slice (maximum) |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Complete search | `POST /api/trips/{id}/search` → 200 `{status:"complete", offers[], warnings:[], searchedAt, retrievedAt, freshness, notice}`; each offer shows provider, title, schedule, price (`amount`,`currency`), `available`, `restrictions`. |
| B2 | Access | Viewer, editor and organizer may search; non-member → 404; no/invalid token → 401. |
| B3 | Trip defaults | Omitted `destination`/`startsOn`/`endsOn` default to the trip's first destination and dates; explicit values override. |
| B4 | Validation | `travelers` outside 1–20, unknown `category`, transport without `origin`, bad dates → 422 with field errors; the provider is not called. |
| B5 | Partial | One supplier failing → 200 `status:"partial"`, healthy offers kept, provider warnings passed through (`providerId`, `code`, `message`). |
| B6 | Empty | No matches → 200 `status:"empty"`, `offers:[]`, no warnings (distinct from failure). |
| B7 | Failed | All suppliers failing → 503 `SEARCH_FAILED` with `details.reason`; a rate-limited single supplier → 429 `RATE_LIMITED`. |
| B8 | Bounded waiting | Provider unreachable, or slower than `PROVIDER_TIMEOUT_SECONDS` → 503 `SEARCH_FAILED` (`details.reason` `PROVIDER_UNAVAILABLE` / `PROVIDER_TIMEOUT`) within the timeout; no unbounded wait. |
| B9 | Quotes are not bookings | Every offer carries `priceType:"quote"` and `guaranteed:false`; the response carries a human-readable `notice`. |
| B10 | Freshness | Response exposes provider `searchedAt`, our `retrievedAt`, per-offer `validUntil`, and `freshness.expiresAt` (earliest `validUntil`, null if no offers). |
| B11 | Untrusted provider data | A malformed or contract-violating provider response → 503 `SEARCH_FAILED` (`PROVIDER_BAD_RESPONSE`); nothing from it is passed on. |
| B12 | Provider auth failure | Provider answering 401 (bad configured token) → 503 `SEARCH_FAILED` (`PROVIDER_AUTH`); the user is not told secrets. |
| B13 | Data minimization | The request sent to the provider contains only `category`, `destination`, `origin`, dates, `travelers`, `providerId` — no user or trip identifiers — plus the service bearer token. |

## Failure modes & guarantees
- Search is read-only and idempotent: no retries inside the request (the user retries); documented.
- Guarantee: a failure is never shown as an empty result, and an empty result is never shown as failure.
- Limit: no caching; each search hits the provider (freshness is explicit instead).

## Interfaces touched
`POST /api/trips/{tripId}/search` (capability `view`). Provider: `POST /v1/offers/search`. Module `travel/providers/client.py` (the only place that speaks HTTP to the provider).

## Security (from docs/sdd/security.md)
| Threat (OWASP ref) | Control | Test |
|--------------------|---------|------|
| API1/API5 | `require_trip_role("view")` | B2 |
| API7 SSRF | provider URL from config only, never from request | B13 (+ schema has no URL field) |
| API10 unsafe consumption | strict response validation, bounded timeout | B8, B11 |
| API4 consumption | field caps, provider timeout | B4, B8 |
| Privacy | no user/trip ids sent to provider | B13 |

## Assumptions / Ambiguities
- Any participant may search (PRD: "As a participant"); not restricted to editors.
- The provider's warnings are passed through verbatim so the UI can name the failing supplier.
- Search is trip-scoped (needed for authorization and defaults).

## Test plan
Pytest against the **real mock process over HTTP** (fault injection via its control interface, used by tests only); a tiny in-test HTTP server for malformed responses and request capture.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
| Uses provider contract; shows price, currency, schedule, availability, restrictions | B1 | `test_b1_*` | DONE |
| Distinguish complete / partial / empty / failed | B1, B5, B6, B7 | `test_b1_*`, `test_b5_*`, `test_b6_*`, `test_b7_*` | DONE |
| Results useful when another supplier fails | B5 | `test_b5_*` (real mock fault injection) | DONE |
| Estimates/offers not shown as confirmed or guaranteed | B9 | `test_b9_*` (UI copy: US-03c) | DONE (API) |
| Freshness is clear | B10 | `test_b10_*` (display: US-03c) | DONE (API) |
| No indefinite waiting (cross-cutting) | B8 | `test_b8_*` | DONE |
