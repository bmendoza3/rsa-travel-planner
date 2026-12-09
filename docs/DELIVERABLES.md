# Deliverables status (candidate guide → this repo)

Honest, living checklist. Source: `docs/assignment/candidate-guide.md` ("Deliverables"). ✅ done · 🟡 partial · ⬜ not started.

| # | Required deliverable | Status | Where / what is missing |
|---|----------------------|--------|-------------------------|
| 1 | Repository with frontend, backend, provider mock, read-only MCP layer, assistant integration, tests | ✅ | `frontend/` (20 tests), `backend/` (319, 6 opt-in model-backed), `mock/` (117), `mcp/` (29), assistant in `backend/src/travel/services/assistant.py` |
| 2 | Supplied OpenAPI contract, unchanged | ✅ | `contracts/provider/openAPI.json` (SHA-256 verified by `scripts/check.sh`) |
| 3 | Sample data + instructions to reproduce mock behavior | ✅ | `mock/README.md`, fixtures in `mock/src/mock_provider/fixtures.py`, `docs/DEMO.md` |
| 4 | Everything needed to run + example configuration | ✅ | `.env.example`, `docker-compose.yml` (all services, healthchecks, named volumes for data retention), Dockerfiles; `/healthz`, `/readyz`, orderly worker shutdown (`docs/sdd/specs/OPS-01-readiness-shutdown.md`). Verified: images build, stack starts healthy, login works |
| 5 | README: setup, checks, tests, evaluations, deployment approach | ✅ | `README.md`, `docs/deployment-aws.md` |
| 6 | Short architecture explanation | ✅ | `docs/ARCHITECTURE.md`, ADRs, specs |
| 7 | Demo walkthrough (workflow + failure/concurrency) | ✅ | `docs/DEMO.md` (scenarios mapped to tests) |
| 8 | Committed development harness + AI usage note | ✅ | `CLAUDE.md`, `.claude/`, `docs/sdd/`, `scripts/check.sh`, `docs/ai-usage.md` |
| 9 | Reproducible evals (deterministic vs model-backed) | ✅ | Deterministic: `evals/` (12 cases). Model-backed: run once with Groq `openai/gpt-oss-120b` → 6/6 pass the asserted checks (grounding, read-only); wording/tool metrics are reported, not asserted; answers reviewed by hand (intent met 6/6; two defects: garbled dates, unsupported UI guidance) — `evals/reports/model-gpt-oss-120b-2026-12-09.md`. Single run, one model: shows guarantees hold, not recommendation quality |

## Known limits (honest status)
- Found with a real model: garbled dates (2 of 6 answers) and unsupported UI guidance. Mitigated afterwards (US-11 B14/B15): dates are verified against tool output and reported in `limitations` (regex heuristic); the prompt forbids describing screens/support (not detected automatically). **Not re-run with a real model after the fix.**
- Assistant quality with a real model is only lightly measured (one run, one model, wording metrics not asserted); `FakeLLM` proves wiring and guarantees.
- Frontend is functional, not polished. Nothing is deployed (AWS doc is a proposal).
- Simplifications: SSE by DB polling, no event pruning, in-memory assistant rate limit, synchronous bounded retries, per-trip (not per-item) versioning.

Per-story status lives in the traceability table of each spec in `docs/sdd/specs/`.
