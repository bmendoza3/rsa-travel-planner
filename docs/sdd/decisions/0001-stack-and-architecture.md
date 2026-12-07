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
| 4 | **Job queue in Postgres behind an interface** (lease + heartbeat, `SKIP LOCKED`) | Redis (+outbox), in-process asyncio | Job and state change in one transaction; recoverable after crash; one fewer component. Redis/SQS is a drop-in evolution behind the interface. Limit: modest throughput. |
| 5 | **SSE + snapshot GET** for status | WebSocket, polling | One-way status fits the need; `Last-Event-ID` resume; clients can always re-read state, so no correctness depends on every event arriving. |
| 6 | **Optimistic concurrency per trip** (`version`, `ETag`/`If-Match`, 409 with current state and diff) | Per-item merge, pessimistic locks, CRDT/OT | Minimal mechanism satisfying US-06; no orphan locks. Limit: non-overlapping edits by different users still conflict; per-item versions are the documented evolution. |
| 7 | **LLM-agnostic**: own `LLMClient` interface + own agent loop; `FakeLLM` for deterministic tests; real adapter chosen later | Provider agent SDK | Control over per-user authorization, limits, logging; no lock-in. |
| 8 | **Provider contract frozen** (SHA-256 checked in the gate) | — | The app only talks to the provider over HTTP via the contract. |

## Consequences
- One deployable backend image used for API and worker (different entrypoints); Postgres is the only stateful dependency besides stored files.
- Queue, LLM and provider access sit behind interfaces to keep evolution paths open.

## Open items (to be decided and appended here)
ORM/migrations · document format · file storage · test-identity auth · frontend stack · mock implementation approach · repo layout.
