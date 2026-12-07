---
description: Red→green→refactor for an approved spec (e.g. /tdd docs/sdd/specs/US-07-*.md)
argument-hint: <spec path>
---
Implement **$ARGUMENTS** with strict TDD. The spec must be `approved`; if not, stop and say so.

1. **Red:** write failing tests for the next behavior(s), named/tagged with behavior ids. Run them; show the failure and confirm it fails for the intended reason (not import/setup errors).
2. **Green:** minimum code to pass. Run tests.
3. **Refactor:** tidy with tests green.
4. Repeat per behavior. Prefer real DB / real HTTP to the mock / fault injection over mocking our own code.
5. Update the spec's Traceability table. Run `scripts/check.sh` and report its real output.
6. Commit per logical step (Conventional Commits). Do not push unless asked.
