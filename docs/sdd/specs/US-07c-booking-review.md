# US-07c — Review current terms before booking

Status: implemented
Cafés: ☕☕ (provider read 1 · authz 1 · behaviors 6 → 1; total 3→ ☕☕)
Parent: US-07-08-bookings.md
PRD: US-07 "Price and availability are checked before a booking is confirmed."

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Review all bookable items | `GET /api/trips/{id}/booking-review` (editor+) checks every itinerary item **without an active booking** against the provider (`GET /offers/{id}`). |
| B2 | Classification per item | `ready` (same revision, available), `price_changed` (revision differs, available; shows saved price, current price, delta), `unavailable`, `not_found`, `check_failed` (provider error/timeout; never reported as ready). |
| B3 | Current terms returned | Each entry includes the current `offerRevision`, `price`, `validUntil`, so the client can submit them as expected terms. |
| B4 | Booked items excluded | Items with an active booking are listed under `alreadyBooked` with their booking id/status, not re-reviewed. |
| B5 | Read-only | Review changes nothing (no itinerary version bump, no bookings). |
| B6 | Permissions | viewer 403, outsider 404, editor/organizer 200. |
| B7 | Bounded | Per-call provider timeout applies; one failing item does not fail the review (`check_failed` for that item). |

## Security
Offer ids come from our own stored snapshot (already allowlisted); responses contain only offer terms; authz before provider calls (B6).

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Price and availability checked before booking | B1–B4, B7 | `tests/test_us07c_review.py` | DONE |
