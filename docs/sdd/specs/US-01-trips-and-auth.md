# US-01 — Create and return to a trip (+ authentication)

Status: implemented
Cafés (complexity): ☕☕ planned (4 pts)
Parent / slice: none
PRD source: docs/assignment/prd.md#us-01--create-and-return-to-a-trip

## Intent
An organizer defines a trip (destinations, dates, USD budget) and finds it again in later sessions and after restarts. Test identities authenticate with signed tokens that every channel will reuse.

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 2 | 11 behaviors |
| Channels | 0 | REST only |
| State & concurrency | 1 | DB invariants (constraints), no concurrency yet |
| External integration & failures | 0 | none |
| Data migration | 1 | first schema (Alembic) |
| Security surface | 1 | JWT validation, object-level authz basics |
| **Total → cafés** | 5 → ☕☕☕ | single slice |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Login | Seeded user + correct password → 200 `{accessToken, tokenType:"bearer", expiresIn}`. |
| B2 | Uniform login failure | Wrong password or unknown email → 401 with identical body (no user enumeration). |
| B3 | Token verification | Missing, malformed, expired, wrong-signature, or `alg=none` token → 401 on every protected route. |
| B4 | Create trip | Valid body → 201; trip has id (UUIDv7), `version=1`, caller becomes organizer. |
| B5 | Validation feedback | Invalid/incomplete input → 422 with `errors:[{field,message}]` and **nothing saved**: name empty/>120; destinations empty, blank item, >10 items; `startsOn > endsOn`; budget not a decimal string with ≤2 fractional digits, negative, or > 9,999,999,999.99; missing fields. |
| B6 | Return later | `GET /api/trips/{id}` as a member returns all saved fields and the caller's `role`. |
| B7 | List own trips | `GET /api/trips` returns only trips where the caller is a member, newest first. |
| B8 | Survives restart | After disposing the app/engine and creating a new app instance, the trip is still returned. |
| B9 | Non-member isolation | Non-member `GET` of an existing trip → 404 (same body as a nonexistent id). |
| B10 | No mass assignment | Client-supplied `id`, `version`, `createdBy`, `role` are ignored. |
| B11 | Money exactness | Budget `"1234.50"` round-trips exactly as `"1234.50"`; no float conversion. |

## Failure modes & guarantees
- A rejected request never creates a partial trip (trip + organizer membership are one transaction).
- Guarantee: saved trips are durable in PostgreSQL; constraints (CHECKs) back the validation (dates order, non-empty destinations, non-negative budget) so bad data cannot enter through any path.
- Limit: no login throttling (accepted risk, see ADR 0002).

## Interfaces touched
`POST /api/auth/login`, `POST /api/trips`, `GET /api/trips`, `GET /api/trips/{tripId}`. Tables: `users`, `trips`, `trip_members` (membership used here only for the creator; sharing in US-02).

## Data & migrations
Alembic revision 0001: `users(id uuid pk, email unique citext-like lower, display_name, password_hash)`, `trips(id uuid pk, name, destinations text[] CHECK cardinality 1..10, starts_on, ends_on CHECK starts_on <= ends_on, budget numeric(12,2) CHECK >= 0, version int default 1, created_by fk, created_at, updated_at)`, `trip_members(trip_id fk, user_id fk, role CHECK in (organizer,editor,viewer), pk(trip_id,user_id))`.

## Security (from docs/sdd/security.md)
| Threat (OWASP ref) | Control | Test |
|--------------------|---------|------|
| API1 BOLA | membership check on every trip access; non-member 404 | B9 |
| API2 broken auth | pinned-alg JWT verification, expiry, uniform login failure, argon2 | B2, B3 |
| API3 property-level | explicit request schemas, ignored server-owned fields | B10 |
| API4 consumption | field length/array caps, body size cap | B5 |
| API8 misconfig | secrets from env, uniform errors without stack traces | B3, B5 |
| ASVS logging | never log tokens/passwords | review |

## Assumptions / Ambiguities
- "One or more destinations" modeled as an ordered list of free-text names (1–10); not validated against provider fixture names (search will simply return no results for unknown ones).
- Trip dates are plain calendar dates; no timezone handling.
- Seed users (demo): ana (organizer by creating), beto, carla, dan; password from `SEED_PASSWORD` (default `demo-password`, a documented demo fixture, not a secret).

## Test plan
Deterministic pytest against real Postgres (migrations applied by the test harness). No model-backed tests.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
| Trip records destinations, dates, USD budget | B4, B6, B11 | `test_b4_*`, `test_b6_*`, `test_b11_*` | DONE |
| Return in another session | B6, B7 | `test_b6_*`, `test_b7_*` | DONE |
| Survives restart | B8 | `test_b8_trip_survives_application_restart` | DONE |
| Invalid/incomplete input gives actionable feedback | B5 | `test_b5_*` (13 cases, nothing saved) | DONE |
