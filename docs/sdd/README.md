# Spec-Driven Development process

Specs are the contract between the PRD and the tests. Flow per user story:

```
PRD acceptance criteria ─▶ spec (behaviors B1..Bn, failure modes, guarantees)
                        ─▶ failing tests, each tagged with its behavior id
                        ─▶ implementation ─▶ gate (scripts/check.sh)
```

## Conventions

- File: `specs/<US-xx>-<slug>.md`, from `TEMPLATE.md`. Status: `draft → approved → implemented`.
- Every PRD bullet maps to ≥1 behavior id (`B1`…). Tests reference it: name or marker `US01_B2`.
- A spec's **Traceability** table is the evidence of coverage; keep it current. A criterion not implemented is marked `NOT DONE` with impact — never omitted.
- Cross-cutting decisions go to `decisions/NNNN-title.md` (ADR: context, options, decision, consequences).
- Build order (vertical slices): provider mock + client/search → trips/permissions/itinerary/concurrency → bookings → documents → MCP/assistant → evals/docs.
- Complexity is scored in cafés (`cafes.md`); specs above 3 ☕ are split into slices before approval. Re-score after implementation.
