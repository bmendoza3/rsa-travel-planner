# US-07d — Explicit checkout with definitive outcomes

Status: implemented
Cafés: ☕☕☕ (behaviors 2 · state 2 · provider 1 · migration 1 · authz 1 = 7 → this slice is bounded by excluding retries/unknown handling/reconcile → 6)
Parent: US-07-08-bookings.md

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Explicit action | `POST /api/trips/{id}/checkout` with `items:[{itemId, expectedOfferRevision, expectedPrice}]` (1..20, unique ids); nothing is booked by search, add-to-itinerary or review. |
| B2 | Intent first | For each item a booking row `submitting` with generated `clientReference` and `Idempotency-Key` is committed **before** the provider call; the provider receives exactly those values and the user's expected terms. |
| B3 | Confirmed | Provider `confirmed` → `confirmed`; stores provider booking id, accepted offer snapshot and accepted price. |
| B4 | Pending / failed | Provider `pending` → `pending`; provider `failed` → `failed` with provider code/message. |
| B5 | Changed terms need confirmation | Provider 409 `OFFER_CHANGED` → local `failed/OFFER_CHANGED`; result carries the **current** terms (fetched from the provider) so the user can confirm and re-submit; no automatic rebooking at the new price. |
| B6 | Unavailable / unknown offer | 409 `OFFER_UNAVAILABLE` → `failed/OFFER_UNAVAILABLE`; 404 → `failed/OFFER_NOT_FOUND`; neither is ever reported as booked. |
| B7 | Provider rejections | 429 → `failed/RATE_LIMITED` (nothing created, retry later with a new intent); 400/401 → `failed/REQUEST_REJECTED` (logged, no detail leaked). |
| B8 | Indefinite outcomes | Timeout/503/unreachable/unexpected → local `unknown` (retries are US-08a, reconciliation US-08b); never `failed`, never `confirmed`. |
| B9 | Partial outcomes | Items are processed independently; the response lists every item outcome plus `nextSteps` per outcome (e.g. unknown: "do not rebook; check status"). One failure never hides or reverses another confirmed item. |
| B10 | No double booking | A second checkout for an item with an active booking → that item `already_active` (no provider call); concurrent checkouts for the same item → exactly one provider call. |
| B11 | Reads | `GET /api/trips/{id}/bookings` (view) lists bookings with status/failure/accepted price; `GET .../bookings/{bookingId}` detail; scoped to the trip. |
| B12 | Item guard | Removing an itinerary item with an active booking → 409 `ITEM_HAS_BOOKING`; failed bookings do not block. |
| B13 | Terms accepted by the item itself | Item must belong to the trip (404 otherwise); `expectedPrice` currency USD only; malformed → 422 before any provider call. |
| B14 | Permissions | viewer 403 / outsider 404 on checkout; viewer can read bookings; outsider 404. |
| B15 | Audit | Each checkout is recorded in `checkouts` (who, when, item count). |

## Security
Authz before provider calls; amounts as strings validated by pattern; no provider raw error text returned; keys/references never exposed to non-members (booking read excludes the idempotency key); max 20 items; hostile ids rejected (422).

## Assumptions / ambiguities
- A terms change is recorded as a `failed` local attempt (provider created nothing); the user's next confirmed attempt is a **new intent**.
- Itinerary snapshot is not rewritten on booking; the booking holds its own accepted snapshot.

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Explicit user action | B1 | `tests/test_us07d_checkout.py` | DONE |
| Changed price requires confirmation | B5 | same | DONE |
| Unavailable not presented as booked | B6 | same | DONE |
| Accepted offer/price retained | B3 | same | DONE |
| Partial outcomes visible with next steps | B9 | same | DONE |
