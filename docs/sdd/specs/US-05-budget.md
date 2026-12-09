# US-05 — Understand the budget

Status: implemented
Cafés: ☕☕ (behaviors 2 · DB read 1 · authz 1 = 4)
PRD source: docs/assignment/prd.md#us-05

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Itemized lines | `GET /api/trips/{id}/budget` (viewer+) returns one line per itinerary item: title, category, `amount` (USD, 2 decimals), `kind` (`estimate` \| `confirmed`), booking status if any. |
| B2 | Estimate vs confirmed | `confirmed` only when the item's booking is `confirmed` (amount = the provider's **accepted** price). Everything else (no booking, `submitting`, `pending`, `unknown`, `failed`) is an `estimate` using the saved quote, flagged with the booking status so uncertainty is visible. |
| B3 | Totals | `confirmedTotal`, `estimatedTotal`, `total` (exact sums). |
| B4 | Budget comparison | `budget`, `remaining = budget - total` (may be negative), `status` = `within`/`over`, `usedPercent` of budget. |
| B5 | Stable history | A confirmed line never changes when the provider later changes the offer price; it also exposes the saved quote (`quotedAmount`) when it differs from the accepted price. |
| B6 | Rounding | Money is `Decimal`/`NUMERIC(12,2)`; sums are exact (no rounding needed). `usedPercent` is rounded half-up to 1 decimal; `0.0` when budget is `0.00`. Documented in `notes`. |
| B7 | Per-option pricing | Prices cover the whole option for its travelers; nothing is multiplied or divided (stated in `notes`). |
| B8 | Permissions | viewer/editor/organizer 200; outsider 404. |

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Costs match selection, estimate vs confirmed | B1–B3 | `tests/test_us05_budget.py` | DONE |
| USD itemized / totals / budget comparison | B1, B3, B4 | same | DONE |
| Rounding documented and reproducible | B6 | same | DONE |
| Confirmed prices stay understandable | B5 | same | DONE |
