---
description: Start or refine an SDD spec for a user story (e.g. /spec US-07)
argument-hint: <US-xx>
---
Write or update the spec for **$ARGUMENTS**.

1. Read the story's section in `docs/assignment/prd.md` and the relevant parts of `contracts/provider/openAPI.json`, plus existing specs in `docs/sdd/specs/` and ADRs for consistency.
2. Create/update `docs/sdd/specs/<US-xx>-<slug>.md` from `docs/sdd/TEMPLATE.md`. Map every acceptance bullet to behaviors; fill failure modes, guarantees, permissions per role, assumptions.
3. Score the spec in cafés per `docs/sdd/cafes.md`. If >3 ☕, do not write a monolithic spec: propose slices (seam + per-slice score), create a parent index spec plus the first slice, and ask the user to confirm the split.
4. List open questions that need the user's decision and ask them concisely (recommend a default for each).
5. Do NOT write production code or tests yet. Stop when the spec is ready for approval.
