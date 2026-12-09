# ADR 0003 — Bookings, documents, events, MCP, frontend and packaging

Status: accepted. Each row was put to the project owner as options with pros/cons before implementation (see `docs/ai-usage.md`); written down here after the slices were built, because ADR 0001 only covered the baseline. Late recording is a process deviation, noted honestly.

| # | Decision | Alternatives considered | Why / accepted limit |
|---|----------|------------------------|----------------------|
| 21 | **One booking per itinerary item + a checkout batch** | One booking per trip | The contract books one offer per booking; partial results (PRD US-08) are natural and retry is per item. Cost: more rows and UI. |
| 22 | **`Idempotency-Key` and `clientReference` are UUIDs persisted when the intent is created, before calling the provider** | Deterministic key from trip+item+counter | Retries reuse the same key; a counter bug could create duplicates or `REFERENCE_CONFLICT`. A retry after a definitive failure creates a new intent. |
| 23 | **Up to 3 attempts with the same key, then local `unknown`, then reconcile** | Fail fast; unlimited retry | Uncertainty is never turned into success or failure. Limit: retries run synchronously inside the request (bounded). |
| 24 | **Reconciliation: periodic job in the queue (~24 h window) + manual refresh button** | Manual only; webhook | Recovers by itself after restarts via `GET /bookings/by-reference`; a 404 can mean "still in flight". Beyond the window it needs manual action. Two paths to one end is the most debatable piece. |
| 25 | **Document = frozen snapshot taken at request time; PDF rendered from it** | Render live from current data | The document corresponds to an identifiable moment; a retry yields the same content. Cost: duplicated data. |
| 26 | **One active job per (trip, version); reuse if already ready** | One job per click | Repeated requests do not duplicate work or files. |
| 27 | **PDF with ReportLab behind a `DocumentRenderer` interface** | WeasyPrint, headless Chromium | Fast, low memory, no native dependencies, near-deterministic output (good for hashing/tests); less pretty. Interface allows swapping. |
| 28 | **MCP as a separate process (Streamable HTTP) that calls the REST API with the caller's token** | In-process tools; remote MCP via an LLM vendor | Authorization lives in one place; read-only by construction (GET only); reproducible on localhost. Cost: one more process and hop. |
| 29 | **Assistant tools: get_trip, list_itinerary, get_budget, list_bookings, get_document_status, search_options** | Fewer tools; write tools | All read-only; `search_options` queries the provider (no booking, no inventory hold). Surface: per-user rate limit and result caps. |
| 30 | **SSE with a `fetch`-based client (Authorization header)** | Native `EventSource`, one-time ticket, JWT in the query string | `EventSource` cannot send headers; a query-string token leaks into logs/history (OWASP). |
| 31 | **SSE events are invalidations with ids; clients re-read via REST** | Push full state | Losing an event is harmless (PRD: recover state without relying on every notification); permissions are applied on the REST read. Cost: one extra GET per event. |
| 32 | **Token in `sessionStorage`** | httpOnly cookie + CSRF | Same token across REST/SSE/MCP and simple to test; exposed to XSS. Production next step: httpOnly cookie + SameSite + CSRF. |
| 33 | **Frontend served by nginx with an `/api` proxy (SSE unbuffered)** | Backend serves static files | One origin, no CORS; `proxy_read_timeout` above the SSE lifetime. |
| 34 | **Single `docker-compose.yml` (db, mock, backend, worker, mcp, frontend); migrations and seed run when the backend starts; healthchecks** | Separate migration job | Works from a clean clone. With several backends migrations would run N times (Alembic is idempotent); in production use a one-off task. |
| 35 | **Build order: backend → MCP/assistant → UI → evals → docs** | UI first | The riskiest guarantees are verified first; the UI sits on a stable API. Accepted: a very simple UI. |
| 36 | **Postgres queue stays a single class, `PostgresJobQueue`, not an abstract interface** | Interface + Redis/SQS adapter | One implementation does not justify an abstraction. Only `LLMClient` and `DocumentRenderer` are real interfaces. |
