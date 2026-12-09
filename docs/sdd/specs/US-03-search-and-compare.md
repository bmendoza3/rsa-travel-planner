# US-03 — Search and compare travel options (parent / index)

Status: implemented (split into US-03a mock + US-03b backend; UI in frontend)
Cafés (complexity): ☕☕☕☕ planned (7 pts) → **split into slices**; each slice ≤3 ☕
Parent / slice: parent
PRD source: docs/assignment/prd.md#us-03--search-and-compare-travel-options

## Intent
A participant compares transport, accommodation and activities from several suppliers, understands whether the result is complete, partial, empty or failed, and never mistakes an offer for a confirmed booking or a guaranteed price.

## Complexity score (see docs/sdd/cafes.md)
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 2 | mock + client + presentation: >6 |
| Channels | 2 | provider HTTP, our REST API, UI |
| State & concurrency | 0 | search is stateless; no inventory hold |
| External integration & failures | 2 | partial supplier failure, 429/503, timeouts |
| Data migration | 0 | none |
| Security surface | 1 | bearer auth, input validation, untrusted provider data |
| **Total → cafés** | 7 → ☕☕☕☕ | split |

## Slices
| Slice | Scope | Est. | Spec |
|-------|-------|------|------|
| US-03a | Provider mock: fixtures, `POST /v1/offers/search`, per-supplier fault injection, controllable clock, schema conformance | ☕☕ | `US-03a-mock-search.md` |
| US-03b | Backend provider client + search aggregation: timeouts, status model (complete / partial / empty / failed), freshness metadata, no "confirmed" semantics | ☕☕ | to write after 03a is implemented |
| US-03c | Frontend presentation of the four states, price/currency/schedule/availability/restrictions, freshness label | ☕ | to write with the frontend slice |

Cross-slice invariants: money is a USD decimal string end-to-end (no floats); offer price covers all travelers and the whole segment/stay/activity (never re-multiplied); `searchedAt` comes from the provider and is surfaced as freshness; search never holds inventory.

## Traceability (PRD → slice)
| PRD criterion | Slice(s) | Status |
|---------------|----------|--------|
| Search uses contract and shows price, currency, schedule, availability, restrictions | 03a (data), 03b (pass-through), 03c (display) | NOT DONE |
| Distinguish complete / partial / empty / failed | 03a (wire behavior), 03b (status model), 03c (display) | NOT DONE |
| Results remain useful when another supplier fails | 03a, 03b | NOT DONE |
| Offers not presented as confirmed bookings or guaranteed prices | 03b (model), 03c (copy) | NOT DONE |
| Freshness is clear | 03b (`searchedAt`), 03c (display) | NOT DONE |
