# Cafés: spec complexity and slicing

Cafés (☕) measure how dense a spec is. They exist to keep work atomic: **no spec above 3 ☕ is approved or implemented as one piece.**

## Scoring (0–2 per factor, migration 0–1)

| Factor | 0 | 1 | 2 |
|---|---|---|---|
| Behaviors (B#) | ≤3 | 4–6 | >6 |
| Channels touched (REST / SSE / MCP / files / worker) | 1 | 2 | ≥3 |
| State & concurrency | stateless | DB invariants | concurrency, async, or crash recovery |
| External integration & failures | none | provider, happy path or one failure | partial failure, unknown outcome, retries |
| Data migration | none | yes | — |
| Security surface | low | authz matrix | multi-channel authz or LLM |

| Sum | Cafés | Rule |
|---|---|---|
| 0–2 | ☕ | one slice |
| 3–4 | ☕☕ | one slice |
| 5–6 | ☕☕☕ | one slice (maximum) |
| 7–8 | ☕☕☕☕ | **must split** into slices ≤3 ☕ |
| ≥9 | ☕☕☕☕☕ | **must split**; parent becomes an index |

## Slicing

- Slice = its own spec (`US-08a-…`, `US-08b-…`), own red→green→commit cycle, independently demonstrable and testable.
- Prefer slicing along a seam: a state transition, a channel, a failure mode, or a layer boundary — not "half of each".
- The parent spec keeps intent, the full PRD traceability table, and links to slices; each criterion points to the slice that proves it.
- Cross-slice invariants (e.g. booking state machine) go in an ADR or the parent so slices don't contradict each other.

## Calibration

After implementing, re-score and record planned vs actual in the spec header. Large gaps ⇒ adjust the rubric (note it in this file's changelog). This is evidence of estimation discipline for the review.
