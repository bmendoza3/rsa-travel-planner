# Architecture (short)

Decisions, alternatives, guarantees and limits. Full rationale per decision: `docs/sdd/decisions/` and the
per-story specs in `docs/sdd/specs/` (each has a traceability table to tests).

```
 browser ──► nginx(frontend) ──► backend (FastAPI) ──► PostgreSQL
                │ SSE               │  ▲  │ HTTP, frozen contract
                │                   │  │  └────────► provider (mock)
                │             worker (same image) ──► jobs, documents, reconciliation
                └─ assistant ► backend ► MCP server (read-only) ► backend REST (caller's token)
```

## Decisions and alternatives

| Area | Choice | Alternatives | Why |
|------|--------|--------------|-----|
| Shape | Modular monolith + worker + MCP process + mock | Microservices | Local ACID across trips/itinerary/bookings; fewer failure modes; heavy work already behind a queue |
| Data | PostgreSQL, SQLAlchemy 2, Alembic, `NUMERIC(12,2)` | SQLite, floats | Row locks, `SKIP LOCKED`, constraints, exact money |
| Concurrency | `trips.version` + ETag/`If-Match`, guarded `UPDATE … WHERE version = :v` → 409 with current state and `changesSince` | Per-item merge, locks, CRDT | Smallest mechanism that never loses a saved change |
| Booking | Intent (UUID `clientReference` + `Idempotency-Key`) persisted before the provider call; 3 attempts with the same key; indefinite outcome ⇒ `unknown`; reconcile via `GET /bookings/by-reference` | Fire-and-forget, saga engine | Duplicates impossible within the provider's idempotency contract; never claims success/failure it does not know |
| Jobs | Postgres queue (`FOR UPDATE SKIP LOCKED`, lease, backoff, dead, dedupe index) in one class, `PostgresJobQueue` | Redis/Celery, in-process | State and job commit atomically; no extra component; swap to SQS later |
| Documents | Frozen JSONB snapshot + hash → ReportLab PDF; atomic write; SHA-256/size verified on download | Render on request, S3 now | Immutable, verifiable; storage is plain functions in `services/documents.py` (a single swap point, no interface class) |
| Live status | SSE of *invalidation* events with ids + snapshot GET; `Last-Event-ID` resume; membership re-checked per poll | WebSocket, polling | One-way; clients can always re-read state, so a lost event never corrupts anything |
| MCP | Separate process, Streamable HTTP, 6 read-only tools, forwards the **caller's** bearer token to the REST API | In-process tools, remote MCP via a provider | Authorization reuses the REST rules; no write tool exists; reproducible on localhost |
| Assistant | Own `LLMClient` interface, own agent loop, `FakeLLM` + OpenAI-compatible adapter | Provider agent SDK | No lock-in; step/rate limits and tool-output-as-data enforced by us |
| Auth | Seeded users + signed JWT (same token in REST/SSE/MCP) | Header trust, real IdP | Allowed by the PRD; enables forged/expired-token tests |
| Frontend | React + Vite + TS, fetch-based SSE (can send `Authorization`) | `EventSource`, HTMX | Functional UI only |

## Guarantees (each backed by tests) and accepted limits

| Guarantee | Evidence | Accepted limit |
|-----------|----------|----------------|
| A saved itinerary change is never silently lost | `test_us06*` (version guard sabotage: 9 tests fail without it) | Edits to different items still conflict (per-item versions = next step) |
| No duplicate bookings from retries/timeouts/double clicks | `test_us07*`, `test_us08*`, mock idempotency tests; partial unique index on active bookings per item | Beyond the provider's idempotency contract we cannot guarantee more; reconciliation window ~24 h |
| Unknown outcomes are shown as `unknown`, never confirmed/failed; terminal states never reversed | `test_us08*` | Retries happen synchronously inside the request (bounded: 3 attempts) |
| Budget counts only `confirmed` as spent; money is Decimal/USD, half-up rounding documented | `test_us05*` | USD only |
| A document is a frozen snapshot; file corruption/missing file is detected, not served | `test_us09b`, `test_us10` | No template versioning; single-node volume (S3 is a drop-in) |
| Permissions identical in REST, SSE and MCP; viewer cannot write; outsider gets 404 | authz matrix tests, MCP tests, SSE tests | Test identities, not a real IdP |
| Assistant is read-only and grounded (amounts and dates) | MCP tool enumeration test; evals (grounding, dates, read-only); `test_us11_dates` | date check is a regex heuristic and invented UI wording is only discouraged by the prompt, not detected; `FakeLLM` proves wiring, **not** model quality; one model-backed run (6/6 on grounding/read-only) is in `evals/reports/`, evals are opt-in; in-memory rate limit per process |
| Live events resume without gaps | `test_us09c` | SSE is DB polling, no event pruning |
| Contract unchanged | `scripts/check.sh` SHA-256 | – |

## Security (OWASP API/LLM, ASVS)

Per-spec security sections (`docs/sdd/security.md`): object-level authorization on every route
(404 for non-members), role checks per action, strict Pydantic input with size caps (64 KiB body),
no stack traces/PII/tokens in logs, argon2 password hashes, JWT validation, parameterized SQL,
download only via authorized endpoint with server-generated filenames, MCP request allowlist and UUID
validation, tool output treated as data (prompt-injection resistance), per-user assistant rate limit,
`/_control` off by default, gitleaks over history, bandit, pip-audit.

## Honest status / known simplifications

- Frontend is functional, not polished; token kept in `sessionStorage` (XSS trade-off documented).
- Assistant quality with a real model: one run with one model; grounding and read-only hold, wording quality not assessed.
- Not deployed anywhere; `docs/deployment-aws.md` is a proposal.
- No event/job table pruning; assistant rate limit not shared across processes.
