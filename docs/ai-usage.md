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
- (Fill in: what AI got wrong and how it was caught.)
