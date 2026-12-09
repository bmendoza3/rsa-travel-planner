# US-09a — Postgres job queue and worker (also runs periodic reconciliation, US-08c)

Status: implemented
Cafés: ☕☕☕ (behaviors 2 · concurrency/crash 2 · migration 1 · channels (worker) 1 = 6)
Parent: US-09/US-10 documents; US-07-08 (08c)
Decision: ADR 0001 #5 (queue in PostgreSQL behind an interface).

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Enqueue | `JobQueue.enqueue(kind, payload, dedupe_key=None, max_attempts=3)` inserts a `queued` job in the caller's transaction. |
| B2 | Dedupe | An **active** (`queued`/`running`) job with the same `dedupe_key` is returned instead of a second one. |
| B3 | Claim without double processing | `claim()` uses `FOR UPDATE SKIP LOCKED`; N concurrent workers never get the same job; sets `running`, `leased_until`, `locked_by`, increments `attempts`. |
| B4 | Lease recovery | A `running` job whose lease expired (worker crash) is claimable again (counts an attempt). |
| B5 | Retry with backoff | `fail(job, error)` re-queues with `run_at = now + backoff·attempts` until `max_attempts`, then `dead` with `last_error`. |
| B6 | Complete | `complete(job)` marks `done`. |
| B7 | Scheduling | Jobs are not claimed before `run_at`. |
| B8 | Worker loop | `run_pending(...)` claims and dispatches by `kind` to handlers until the queue is empty; an unknown kind or handler exception → `fail` (never crashes the loop); handlers must be idempotent. |
| B9 | Reconcile sweep (US-08c) | Handler `bookings.reconcile_sweep` reconciles bookings in `unknown`/`pending`/`submitting` older than `BOOKING_RECONCILE_MIN_AGE_SECONDS`; a scheduler tick enqueues one sweep (dedupe key) — if one is already active nothing is added. Terminal bookings are never touched. |

## Limits (documented)
At-least-once delivery; handlers are idempotent. Single database; throughput bounded by Postgres (Redis/SQS is the documented evolution behind the same interface).

## Traceability
| Requirement | Behaviors | Tests | Status |
|-------------|-----------|-------|--------|
| Long-running work recoverable (cross-cutting) | B3–B5 | `tests/test_us09a_queue.py` | DONE |
| Reconcile unknown outcome automatically (US-08) | B9 | same | DONE |
