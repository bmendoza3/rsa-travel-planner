# Travel planning platform — agent instructions

Take-home for RSA (AI manager role). Source of truth for requirements:
`docs/assignment/prd.md`, `docs/assignment/candidate-guide.md`, and the **unchanged** provider contract `contracts/provider/openAPI.json`.

## Non-negotiable workflow: SDD → TDD

Work is done **one user story (or slice of one) at a time**, in this order. Do not skip steps.

0. **Score** — rate the spec in cafés (☕, `docs/sdd/cafes.md`). **>3 ☕ ⇒ split into atomic slices (own spec each) before any test or code.**
1. **Spec** — write/update `docs/sdd/specs/<US-xx>-<slug>.md` from `docs/sdd/TEMPLATE.md` *before* any code. It maps each PRD acceptance criterion to a testable behavior, lists failure modes, guarantees, and accepted limits. Get user approval on non-obvious decisions.
2. **Red** — write failing tests derived from the spec's behaviors. Run them and **show they fail for the right reason**.
3. **Green** — write the minimum code to pass. No behavior without a test.
4. **Refactor** — clean up with tests green.
5. **Verify** — run `scripts/check.sh` (lint, types, tests, contract hash). Report real output; never claim green without running it.
6. **Commit** — one logical commit per step/slice, Conventional Commits (`test:`, `feat:`, `docs:`, `refactor:`, `chore:`). Spec change and its tests/code may be separate commits; never commit failing tests to `main` unless marked `xfail` with a reason.

If a requirement is ambiguous, record it in the spec under **Assumptions / Ambiguities** (the guide asks for this) instead of silently choosing.

## Rules

- **Contract is frozen.** Never edit `contracts/provider/openAPI.json` (`scripts/check.sh` verifies its SHA-256). The app talks to the provider only over HTTP via that contract — never through the mock's DB or control endpoints.
- **Tests must be able to fail.** Prefer real behavior (real DB, real HTTP to the mock, fault injection) over mocking our own code. Mocks only at true external boundaries (LLM).
- **Deterministic vs model-backed** tests/evals live in separate suites; model-backed ones are opt-in and documented with setup and cost.
- **LLM-agnostic.** Assistant goes through our own `LLMClient` interface; no provider SDK types leak outside adapters.
- **Assistant and MCP are read-only.** No MCP tool may modify itineraries or request bookings; every tool authorizes the *acting user*, not just a trip id.
- **Money:** `Decimal`/minor units only, USD only, documented rounding. Never floats.
- **Config** via environment (`.env.example` committed, `.env` never). No secrets in the repo.
- **Honest status.** Unfinished or simplified behavior is documented as such, with impact. Don't present estimates/unknown outcomes as confirmed.
- **Security is part of every spec** (OWASP API Top 10, LLM Top 10, ASVS): fill the spec's Security section from `docs/sdd/security.md`, and write abuse-case tests (authz matrix across REST/SSE/MCP, forged tokens, injection, oversized input) in the *red* step, not afterward. Never log secrets/tokens/PII.
- **Ask before deciding.** For every relevant implementation decision (data store, queue, protocol, library, format, trade-offs with real alternatives) ask the user via AskUserQuestion with options, pros/cons and a recommendation. Never assume pending decisions. Record the outcome in an ADR (`docs/sdd/decisions/`).
- Don't add layers, services, or abstractions without a spec-level reason (guide: more structure earns nothing).

## Layout

```
docs/assignment/   supplied PRD + candidate guide (read-only reference)
docs/sdd/          SDD process, TEMPLATE.md, specs/ (one per US), decisions/ (ADRs)
docs/ai-usage.md   how AI was used and how output was verified (deliverable)
contracts/provider supplied OpenAPI (frozen) + sha256
.claude/           committed dev harness: commands, settings
scripts/           check.sh and other workflow scripts
```
Application code: `backend/` (FastAPI + worker), `mock/` (provider mock), `mcp/` (read-only MCP server), `frontend/` (React), `evals/` (datasets and reports). Stack and later decisions: ADRs 0001-0003.

## Requirements to use this harness
Claude Code (CLI), `uv` (Python 3.12), Node 22, Docker with compose, `gitleaks`. `scripts/check.sh` is the only definition of "green"; commit code only after it prints `CHECK OK`.

## Commands (slash)

`/spec <US-xx>` start a spec (scores cafés, proposes slices) · `/tdd <spec>` red→green→refactor for a spec · `/verify` run the gate and report honestly · `/security <spec>` OWASP review of a spec/diff · `/adr <title>` record a decision.
