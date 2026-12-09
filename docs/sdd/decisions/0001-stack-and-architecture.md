# ADR 0001 — Stack and architecture baseline

Status: accepted (partially; open items listed at the end)

## Context
Travel planning platform with provider integration, async documents, concurrent editing, and a read-only MCP assistant. The guide values demonstrable guarantees over technology breadth.

## Decisions

| # | Decision | Alternatives considered | Why |
|---|----------|------------------------|-----|
| 1 | **Modular monolith** (+ separate provider mock, + worker process from the same codebase) | Microservices | Local ACID transactions across trips/itinerary/bookings; fewer operational failure modes; module boundaries by responsibility. Heavy work sits behind a queue, so extraction stays cheap. |
| 2 | **Python + FastAPI** | TypeScript (Fastify/Nest) | Official MCP SDK, Pydantic validation at the boundary (OWASP), mypy/pytest tooling. I/O-bound workload. |
| 3 | **PostgreSQL** | SQLite | Concurrent writers, row locks, `SKIP LOCKED`, strict constraints, exact `NUMERIC` for money, full migrations. |
| 4 | **Job queue in Postgres (one class, `PostgresJobQueue`; no abstract interface)** (lease + heartbeat, `SKIP LOCKED`) | Redis (+outbox), in-process asyncio | Job and state change in one transaction; recoverable after crash; one fewer component. Redis/SQS would replace this one class. Limit: modest throughput. |
| 5 | **SSE + snapshot GET** for status | WebSocket, polling | One-way status fits the need; `Last-Event-ID` resume; clients can always re-read state, so no correctness depends on every event arriving. |
| 6 | **Optimistic concurrency per trip** (`version`, `ETag`/`If-Match`, 409 with current state and diff) | Per-item merge, pessimistic locks, CRDT/OT | Minimal mechanism satisfying US-06; no orphan locks. Limit: non-overlapping edits by different users still conflict; per-item versions are the documented evolution. |
| 7 | **LLM-agnostic**: own `LLMClient` interface + own agent loop; `FakeLLM` for deterministic tests; real adapter chosen later | Provider agent SDK | Control over per-user authorization, limits, logging; no lock-in. |
| 9 | **SQLAlchemy 2 + Alembic** | Raw SQL, SQLModel/Tortoise | Fine control of transactions/locks/constraints; versioned migrations. Parameterized queries only. |
| 10 | **Trip document = PDF** generated from a versioned snapshot | HTML, Markdown | Expected deliverable; immutable, hashable. |
| 11 | **Files on a local volume** (temp write + atomic rename; SHA-256, size, path in DB; download only via authorized endpoint; server-generated filenames) (plain functions; no interface class) | MinIO/S3, bytea in Postgres | Detects file/reference mismatches; single-node limit accepted, S3 replaces the file functions. |
| 12 | **Test identities: seeded users + signed JWT**, same token across REST, SSE and MCP | `X-User` header, OIDC/Keycloak | Server-side validation; enables forged/expired token tests. Not a real IdP (allowed by PRD). |
| 13 | **Frontend: React + Vite + TypeScript** | HTMX, Streamlit | Standard; native `EventSource`; functional UI only. |
| 14 | **Provider mock: hand-written FastAPI + schemathesis conformance tests** | Prism/codegen | Needs idempotency, persistence, state transitions, controllable clock and per-supplier fault injection; schemathesis proves schema conformance, own tests prove business rules. |
| 15 | **Layout: `backend/`, `mock/`, `frontend/` at repo root** | apps/packages workspace | Simplest structure that is easy to explain. |
| 16 | **Assistant LLM: `FakeLLM` first; one OpenAI-compatible adapter configured by env (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`)** so Groq, OpenAI-compatible gateways or local servers plug in without code changes. Own agent loop + local MCP client. | Groq remote MCP (Responses API), provider agent SDKs | Remote MCP needs a public HTTPS endpoint, hands loop control and the user token to a third party, and cannot be reproduced on localhost. Remote MCP is documented as an evaluated alternative. Model-backed evals run only when a key is provided. |
| 17 | **Deployment: docker-compose for local; documented AWS reference architecture** (container service + managed Postgres + object storage + secrets manager + observability); nothing deployed | Compose only, Terraform | Satisfies the README requirement without unverifiable IaC. |
| 18 | **Itinerary as normalized rows** (`itinerary_items`: position + offer snapshot incl. price, `validUntil`, `revision`); one `version` per trip | Single JSONB document | SQL constraints, simple expired-price and overlap checks; snapshots keep history meaningful when provider data changes. |
| 19 | **Sharing: organizer adds an existing seeded user with a role** (`trip_members`: organizer/editor/viewer) | Invitation links with tokens | No token leakage surface; invitation system is out of scope per PRD. |
| 20 | **IDs: UUID v7 / ULID** (time-ordered) | UUID v4, serial ints | Unguessable plus index locality. Object-level authorization is still enforced on every access. |
| 21 | **Money: `NUMERIC(12,2)` + `Decimal`**, USD only | Integer cents | Matches the contract's 2-decimal strings; rounding rule documented. |
| 22 | **Bookings: one per itinerary item, grouped by a checkout batch**; `Idempotency-Key` and `clientReference` are UUIDs generated and persisted when the intent is created (before any provider call); retries reuse them; a new attempt after failure is a new intent | One booking per trip; deterministic keys | Natural partial outcomes; retry per item; no counter-based collisions. |
| 23 | **Transport failure policy**: up to 3 attempts with backoff and the same key, then local `unknown`; a worker reconciles via `GET /bookings/by-reference/{ref}` within a bounded window (e.g. 24h) plus a manual refresh action | No auto-retry; manual-only reconciliation | Transient failures heal themselves, uncertainty is never shown as success, and unresolved items recover after restarts. |
| 24 | **Documents: frozen snapshot at request time** (itinerary, costs, booking states, trip version) rendered to PDF by the worker; **one active job per (trip, snapshot version)**, repeated requests return the same job/file | Render from live data; a new job per request | Document is attributable to a moment, retries are reproducible, no duplicate files. |
| 25 | **PDF renderer: ReportLab behind a `DocumentRenderer` interface** | WeasyPrint, headless Chromium | Pure Python, fast, low memory, no native deps, near-deterministic output; WeasyPrint is a local swap if richer styling is needed. |
| 26 | **MCP: separate process (Streamable HTTP); each tool performs read-only `GET`s on the backend REST API with the acting user's token** | MCP inside the backend reading the DB | Single place for authorization; read-only by construction (only GET); one extra hop accepted. |
| 27 | **SSE auth: fetch-based SSE client sending `Authorization`** (no tokens in URLs) | One-time ticket in query, JWT in query | Same JWT as REST/MCP; nothing sensitive in logs or history. |
| 28 | **SSE events are invalidations with ids** (`resource`, `id`, `version`); clients re-read the snapshot via REST, where authorization applies | Full-payload events | Small events, no data leak through the stream, a lost event is harmless (recover by snapshot). |
| 29 | **Assistant tools (read-only, via MCP):** `get_trip`, `list_itinerary`, `get_budget`, `list_bookings`, `get_document_status`, `search_options` (provider search holds no inventory; rate-limited, capped) | Trip data only | Recommendations grounded in fresh offers. |
| 30 | **Build order:** backend → MCP/assistant → UI → evals → docs | Interleaved UI | Highest-weight guarantees verified first; UI sits on a stable API. |
| 8 | **Provider contract frozen** (SHA-256 checked in the gate) | — | The app only talks to the provider over HTTP via the contract. |

## Consequences
- One deployable backend image used for API and worker (different entrypoints); Postgres is the only stateful dependency besides stored files.
- Only the LLM (`LLMClient`) and the PDF renderer (`DocumentRenderer`) are real interfaces; queue, storage and provider access are single classes/functions (one swap point each), deliberately not abstracted.

## Open items (to be decided and appended here)
None for the baseline stack. Slice-level decisions (booking state machine, document job flow, MCP transport) are decided in their specs.
