# ADR 0002 — Backend conventions

Status: accepted (implementation-level choices within ADR 0001; made without separate consultation because they carry no product trade-off — reversible)

| Topic | Choice | Why / alternative |
|-------|--------|-------------------|
| Concurrency model | **Synchronous** FastAPI endpoints + SQLAlchemy 2 (psycopg 3) + `httpx` sync client; SSE endpoint is async | Simpler transactions/locking and tests; FastAPI runs sync endpoints in a thread pool. Async DB would add complexity without a measured need. |
| Module layout | `backend/src/travel/{config,db,models,security,deps,errors,main}.py`, `api/` (routers), `services/` (domain rules), `providers/` (provider client), `jobs/` (queue + worker) | Responsibilities by concern; routers stay thin. |
| Authorization | One dependency (`require_trip_role`) maps capability → minimum role (viewer < editor < organizer); non-members get **404**, insufficient role **403** | Single place, reused by REST, SSE and the MCP-facing REST calls. |
| Errors | Uniform body `{code, message, requestId, errors?}`; validation errors list `{field, message}` | Actionable feedback (US-01); no stack traces. |
| Tests | Real PostgreSQL (docker compose `db`), schema built by **Alembic migrations** (so migrations are tested), tables truncated between tests; HTTP via FastAPI `TestClient`; provider via real HTTP to the mock | Evidence must be able to fail; mocking the DB would hide constraint/locking bugs. |
| Auth | Seeded demo users with argon2-hashed passwords; `POST /api/auth/login` issues an HS256 JWT (`sub`, `exp`); algorithm pinned on verification | Test identities are allowed; verification still rejects forged/expired/`alg=none` tokens. |
| Accepted risk | No login rate limiting (closed demo identities) | Documented; production would add throttling/lockout and an IdP. |
