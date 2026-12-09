# US-08a — Bounded retries with the same intent; local `unknown`

Status: implemented
Cafés: ☕☕☕ (behaviors 1 · concurrency/crash 2 · provider failures 2 · security 0 = 5)
Parent: US-07-08-bookings.md

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Retry indefinite outcomes | Timeout/unreachable/503/malformed answers are retried up to `BOOKING_MAX_ATTEMPTS` (default 3) with backoff (`BOOKING_RETRY_BACKOFF_SECONDS`, linear), always with the **same** `Idempotency-Key` and `clientReference`. |
| B2 | No duplicates | If an earlier attempt was accepted but its response was lost, the retry replays it: exactly one provider booking, local status follows the provider (`confirmed`). |
| B3 | Transient failure recovers | A 503 (nothing created) followed by success → one booking, `attempts` = 2. |
| B4 | Exhaustion → unknown | After the last attempt the booking is `unknown` (never `failed`); `attempts` equals the attempts made. |
| B5 | Definitive answers are not retried | 4xx rejections/429 stop immediately (1 attempt). |
| B6 | Attempts are durable | The attempt counter is committed before each provider call. |

## Accepted limits
- Retries are synchronous inside the request (bounded by attempts × timeout); the background reconciliation (US-08b/c) handles anything slower.

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Retrying the same intent does not duplicate | B1, B2 | `tests/test_us08_recovery.py` | DONE |
| unknown distinguished, never silent success | B4 | same | DONE |
