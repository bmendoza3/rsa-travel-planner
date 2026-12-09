# OPS-01 — Readiness and orderly shutdown

Status: approved (guide: "Setup and deployability — readiness and shutdown behavior")
Cafés: ☕☕ (behaviors 3 · worker + REST 1 · crash/shutdown 1 = 4)
Source: docs/assignment/candidate-guide.md (evaluation area "Setup and deployability")

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Liveness | `GET /healthz` → 200 `{"status":"ok"}`; no auth, no DB access (a DB outage must not make the process look dead). |
| B2 | Readiness | `GET /readyz` → 200 `{"status":"ready"}` when the database answers `SELECT 1`; otherwise 503 `{"status":"unavailable"}`. The body never contains the cause (logged server-side). No auth. |
| B3 | Worker stops between jobs | On SIGTERM/SIGINT the worker finishes the job it is running (completes it normally), claims no further job, and exits with code 0. A job interrupted by a hard kill is still recovered by its lease (US-09a). |

## Compose
`docker-compose.yml` healthchecks: backend → `/readyz`; mock and mcp → TCP connect; worker and frontend start after the backend is healthy.

## Security
`/healthz` and `/readyz` are unauthenticated by necessity (load balancers); they return fixed minimal bodies, no versions, hostnames or error text (OWASP API8 misconfiguration / information leakage).

## Assumptions / accepted limits
- Readiness checks only the database (the provider is an external dependency; its outage is handled per request as `partial`/`unknown`, not by taking the app out of rotation).
- The worker waits for its current job; a very long job delays shutdown until the container's stop timeout, after which the lease mechanism recovers it.

## Traceability
| Behavior | Tests | Status |
|----------|-------|--------|
| B1 | `tests/test_ops01_readiness.py::test_healthz_*` | DONE |
| B2 | `test_readyz_ok`, `test_readyz_db_down_is_503_without_details` | DONE |
| B3 | `test_worker_stops_between_jobs`, `test_worker_process_exits_cleanly_on_sigterm` | DONE |
