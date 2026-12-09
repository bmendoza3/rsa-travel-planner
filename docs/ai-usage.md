# AI usage note

Deliverable required by the candidate guide. Kept up to date as work proceeds.

## Tools and models
- **Development:** Claude Code (CLI). Model per commit trailer: Claude Sonnet 5.5.
- **Runtime assistant:** LLM-agnostic (own `LLMClient`, configured by env). Deterministic tests use an offline `FakeLLM`. One model-backed run used Groq with `openai/gpt-oss-120b` (`evals/reports/`).

## Development harness (committed) and how to use it
| Piece | What it is |
|-------|-----------|
| `CLAUDE.md` | Standing instructions: SDD → TDD order, frozen contract, read-only assistant, honest status, "ask before deciding". |
| `.claude/commands/` | `/spec <US>` score in cafés and write the spec · `/tdd <spec>` red → green → refactor · `/verify` run the gate and report honestly · `/security <spec>` OWASP review · `/adr <title>` record a decision. |
| `docs/sdd/` | Process, cafés scoring, spec template, security checklist, one spec per slice (with a traceability table to tests), ADRs 0001-0003. |
| `scripts/check.sh` | The only definition of "green": contract SHA-256, ruff, mypy strict, bandit, pip-audit, all test suites, gitleaks over the whole history. |

Requirements: Claude Code, `uv` (Python 3.12), Node 22, Docker with compose, `gitleaks`. To repeat the workflow: `/spec US-xx` → approve → `/tdd docs/sdd/specs/US-xx-*.md` → `scripts/check.sh` → commit.

## Who did what
- **Agent (Claude Code):** wrote most of the code, tests, specs and docs, working one slice at a time in the order above.
- **Project owner:** set scope and priorities, answered each design trade-off (the agent presented options with pros and cons and a recommendation before implementing; outcomes are in ADRs/specs), generated and rotated the LLM API key, ran the model-backed evals with their own key, and decided everything that leaves the machine (git identity, force-push, repository visibility).
- **Consequence:** correctness rests on the automated gate, fault injection and the sabotage checks below, **not** on line-by-line human authorship. The owner should be asked to explain and modify any part during review.

## How output was verified
- Spec before tests; tests shown failing (for the right reason) before implementation. That red evidence lived in the working session; it is not committed.
- `scripts/check.sh` before every commit that changes code or tests. Docs-only commits were not run through it.
- Real behavior over mocks: real PostgreSQL + Alembic, real HTTP to the provider mock, real MCP process; fault injection for provider failures.
- **Sabotage checks** (remove a guard, confirm tests fail, restore): version guard (9 tests fail), unknown→failed mapping, lease recovery, checksum verification, frontend conflict guard, date verification (4 fail).
- schemathesis against the unchanged contract for the mock.
- Deterministic evals (no model) separated from the model-backed suite (opt-in, `evals/README.md`).

## What the AI got wrong, and how it was caught
**Mock and gate (early)**
- Mock search accepted `null` optionals, any non-empty token, and returned 405 without `Allow`. The agent's own behavior tests missed it; schemathesis caught it.
- A refactor broke ISO date parsing under pydantic strict mode; existing tests caught it.
- A first "red" run was invalid (wrong stub signature, not missing behavior); redone until failures were behavioral. Another time a scripted edit silently did not apply; caught by reading the failure reasons, not the count.
- **The gate itself was broken:** `scripts/check.sh` recorded failures in a subshell and still ended in `CHECK OK`. Found by reading the output, fixed, and proven by injecting a type error (exit code 1). Lesson: a check that cannot fail is not evidence.

**Bookings to packaging**
- Retry logic changed the number of provider calls and broke earlier tests; fixed by making attempts/backoff explicit test settings, not by weakening assertions.
- `mcp` v2 dropped `FastMCP` (import failed); pinned `mcp<2`. An `ExceptionGroup` hid an `LLMError` behind a 500; fixed with an unwrap and a test.
- One commit was made while the gate was red; fixed in the next commit, and "commit only after `CHECK OK`" applied from then on.

**Self-audit before delivery (found by comparing the repo with the guide, not by tests)**
- Docs claimed the queue and file storage were "behind an interface"; the code has no such interfaces (only `LLMClient` and `DocumentRenderer`). Docs and ADR corrected.
- `DEMO.md` used the category `lodging` (the contract says `accommodation`) and cited test files that do not exist under that name. Found by running the stack and listing the test files.
- The guide evaluates readiness and shutdown behavior and there was none; added `/healthz`, `/readyz`, orderly worker shutdown and compose healthchecks (OPS-01).
- CLAUDE.md required an ADR for every relevant decision but only two ADRs existed; ADR 0003 now records the later decisions (written after the fact: a process deviation). ADR 0002 described a `jobs/` package that does not exist; corrected.

**Found only by using the UI with the real clock (final check)**
- Every booking failed with "terms changed — new price $190.00" (same price). Root cause: the mock's quote deadline slid with the clock (`now + 1 h` on each call), so each lookup had a new `revision`. All 300+ tests used a frozen clock and could not see it; the full automated gate was green while the main workflow was broken in the default setup. Fixed test-first in the mock (stable half-hour quote windows). Lesson: a green gate is not a substitute for running the product.

**Real model through the UI (final check)**
- Asked "what is missing, and is there a transport option that fits my budget?": the model searched transport without the required `origin`, the tool answered only "The request was not valid" (twice), and it ran out of steps. The UI degraded honestly (listed failed tools and limits), but the error was too opaque to self-correct. Fixed: field-level validation messages are passed through the MCP layer, the tool documents `origin`, the prompt tells the model to ask the user (US-11 B16). Deterministic evals could not show this because `FakeLLM` never builds that request.

- Assistant answers showed raw Markdown (`**bold**`, `###`) in the UI; rendered now with react-markdown, with raw HTML, links and images disabled because model output is untrusted (ADR 0003 #37). A first re-check still showed raw text because the browser had cached the old bundle; a hard reload showed the fix, so the container was verified separately (served bundle contains the new code).

**Model-backed evals**
- The first model id the agent suggested (from memory) was retired (HTTP 404); then the free-tier limit returned 429. Added a bounded 429 retry honoring `Retry-After`, logging of the provider error code, and an eval pause option.
- A pytest traceback printed the API key into the working session. The key was rotated; runs now use `--tb=line`. The key never entered the repository (gitleaks over history is clean).
- With a real model, 6/6 cases passed the asserted checks (grounding, read-only), but reading the answers showed garbled dates (`20231`) and invented UI guidance that the automated checks did not catch. Dates are now verified (US-11 B14); invented UI wording is only discouraged by the prompt (B15). **This fix has not been re-run against a real model.** The `mentions` metric turned out to be brittle (literal phrases written for `FakeLLM`).

## Known limits of this process
- One model-backed run, one model: evidence that guarantees hold, not a quality benchmark.
- The deterministic assistant eval proves wiring and guarantees, not model reasoning.
- **Real-model check in the UI found two more defects** (mock quote deadline, MCP error opacity); see above. Frontend tested with component tests, not in a real browser session by automation.
- Nothing is deployed; the AWS document is a proposal.
