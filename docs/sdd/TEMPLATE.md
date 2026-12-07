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

## Security (from docs/sdd/security.md)
Threats relevant to this story (abuse cases, not only happy paths): who must NOT be able to do what, on every channel (REST, SSE, MCP, files). For each: the control and the test that proves it, or `ACCEPTED RISK` + reason.

| Threat (OWASP ref) | Control | Test |
|--------------------|---------|------|

## Assumptions / Ambiguities
Anything the PRD or OpenAPI leaves open, and what we chose.

## Test plan
Deterministic tests (unit / integration / fault-injection) and any model-backed evals, separated.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
