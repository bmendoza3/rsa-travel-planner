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

## Later slices (bookings → packaging): what went wrong and how it was caught
- Retry logic (US-08a) changed the number of provider calls, which silently broke earlier booking tests; caught by the suite, fixed by making attempts/backoff explicit test settings rather than weakening assertions.
- `mcp` v2 dropped `FastMCP`; the first install failed at import. Pinned `mcp>=1.9,<2` after reading the error.
- An `ExceptionGroup` from the MCP task group hid an `LLMError`, so a test saw a 500 instead of the mapped 502; fixed with an explicit unwrap and a test.
- A commit was made once while the gate was red (`5ff4f70`); fixed in the next commit and the rule "commit only after CHECK OK" was applied from then on.
- Sabotage checks (remove the guard, confirm the tests fail) were used for: version guard, unknown→failed mapping, lease recovery, checksum verification, frontend conflict guard.
- The deterministic assistant eval uses `FakeLLM`; it proves wiring/guarantees, not model quality. The model-backed suite exists but is only meaningful with a real key and is reported as not yet run.
- Packaging was verified by actually building the images and logging in through the nginx proxy, not by reading the Dockerfiles.
