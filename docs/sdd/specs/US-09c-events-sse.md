# US-09c — Trip events over SSE (invalidation + resume)

Status: implemented
Cafés: ☕☕☕ (behaviors 2 · concurrency/ordering 2 · channels REST+SSE 1 · migration 1 · authz 1 = 7 → bounded: invalidation only, no payload state → 6)
Cross-cutting PRD: "recover its view state after disconnections without depending on every notification arriving"; US-09 "reloading or reconnecting restores state".
Decision: ADR 0001 (SSE + snapshot GET; invalidation events; fetch-based auth).

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Event log | Every state change a client may display appends a `trip_events` row **in the same transaction**: topics `trip` (trip/itinerary version), `members`, `bookings`, `documents`. Rows carry only `topic`, an optional `ref` (resource id) and `version`; no content. |
| B2 | Order | Ids are strictly increasing per trip in commit order (per-trip advisory lock while inserting). |
| B3 | Stream | `GET /api/trips/{id}/events` (viewer+, `Authorization: Bearer`) is `text/event-stream`: first event `ready` with `lastEventId`; then `invalidate` events `id: N`, `data: {"topic","ref","version"}` for events after the cursor. |
| B4 | Resume | `Last-Event-ID: N` (header) replays every event with id > N first (bounded to 500, then `reset` asking the client to reload). Without it, no history is replayed. |
| B5 | Heartbeat & lifetime | Comment heartbeats keep proxies open; the server ends each connection after `SSE_MAX_SECONDS` and the client reconnects with its last id (bounds resources). |
| B6 | Authorization | 401 without token; outsider 404; the membership is re-checked on every poll — a removed member's stream ends. Events never include other trips' data. |
| B7 | Snapshot remains the truth | Events are hints; the documented client behavior is to reload snapshots on any event, on `ready`, on `reset` and after every reconnect. |

## Limits
Polling the table (default 0.5 s) instead of LISTEN/NOTIFY — simpler, bounded latency; events table is not pruned in this version (documented; a retention job is the evolution).

## Traceability
| Requirement | Behaviors | Tests | Status |
|-------------|-----------|-------|--------|
| Recover view state after disconnection | B3, B4, B7 | `tests/test_us09c_events.py` | DONE |
| Status updates for long operations | B1, B3 | same | DONE |
