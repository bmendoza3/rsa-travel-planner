# US-XX — <title>

Status: draft | approved | implemented
PRD source: docs/assignment/prd.md#us-xx

## Intent
One paragraph: who needs what and why.

## Behaviors
Each is testable and atomic. Given/When/Then.

| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | | |

## Failure modes & guarantees
What can fail (provider down, response lost, concurrent edit, crash mid-operation), and the guarantee we give for each. State the limit we accept.

## Interfaces touched
HTTP endpoints / events / DB tables / MCP tools (with permission rules per role).

## Data & migrations
Tables, constraints, invariants enforced by the DB (not only app code).

## Assumptions / Ambiguities
Anything the PRD or OpenAPI leaves open, and what we chose.

## Test plan
Deterministic tests (unit / integration / fault-injection) and any model-backed evals, separated.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
