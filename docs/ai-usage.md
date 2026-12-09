# AI usage note

_Deliverable required by the candidate guide. Keep updated as work proceeds._

## Tools / models
- Claude Code (CLI) for development; model: see commit trailers.
- Assistant at runtime is LLM-agnostic (configured via env); evals record the model used.

## Development harness (committed)
- `CLAUDE.md` — standing instructions (SDD → TDD, frozen contract, read-only assistant, honest status).
- `.claude/commands/` — `/spec`, `/tdd`, `/verify`, `/adr`.
- `docs/sdd/` — process, spec template, specs, ADRs.
- `scripts/check.sh` — quality gate (incl. contract SHA-256 check).

## How output was verified
- Specs written before tests; tests shown failing before implementation.
- Gate run before every commit; failure scenarios reproduced with fault injection, not only happy-path mocks.
- **What AI got wrong, and how it was caught** (keep appending):
  - Mock search (US-03a): the first AI-written implementation accepted `null` for optional fields, accepted any non-empty bearer token, and returned 405 without `Allow`. Behavior tests I (the AI) wrote did not catch these; schemathesis run against the unchanged contract did. Fixed test-first.
  - A refactor introduced a regression (pydantic strict mode rejecting ISO date strings after a `before` validator); the existing tests caught it immediately.
  - A first "red" run was invalid (errors from a wrong stub signature, not from missing behavior); redone until failures were behavioral.
  - The quality gate itself was broken: `scripts/check.sh` recorded failures inside a subshell, so it printed `FAILED: ... mypy` yet ended with `CHECK OK`. Noticed while reading the output of the first backend run (not by a test). Fixed by propagating failures to the parent shell, and verified by injecting a deliberate type error and observing exit code 1. Lesson: a check that cannot fail is not evidence; prove the gate can fail.
  - US-03b: a scripted edit of `conftest.py` silently did not apply (the formatter had rewritten the target text), so the first "red" run failed on missing fixtures instead of missing behavior. Caught by reading the error reasons rather than the failure count; redone until failures were 404s from the missing route.
  - Concurrency evidence: instead of trusting passing tests, the version guard was deliberately weakened (sabotage/mutation check) to confirm the tests fail; 9 failed, restored → all pass. Repeated 8× to rule out flakiness.
