# Deliverables status (candidate guide → this repo)

Honest, living checklist. Source: `docs/assignment/candidate-guide.md` ("Deliverables"). ✅ done · 🟡 partial · ⬜ not started.

| # | Required deliverable | Status | Where / what is missing |
|---|----------------------|--------|-------------------------|
| 1 | Repository with frontend, backend, provider mock, read-only MCP layer, assistant integration, tests | 🟡 | `mock/` ✅ (54 tests). `backend/`: US-01/02/03b/04/06 done (146 tests, real PostgreSQL + Alembic + real mock process). Bookings, documents, SSE pending. MCP, assistant, frontend ⬜ |
| 2 | Supplied OpenAPI contract, unchanged | ✅ | `contracts/provider/openAPI.json` (SHA-256 verified by `scripts/check.sh`) |
| 3 | Sample data + instructions to reproduce mock behavior | 🟡 | Fixtures in `mock/src/mock_provider/fixtures.py`, behavior in `docs/sdd/specs/US-03a-mock-search.md`; `mock/README.md` ⬜ |
| 4 | Everything needed to run + example configuration | 🟡 | `.env.example` ✅, `docker-compose.yml` (db only so far) 🟡 |
| 5 | README: setup, checks, tests, evaluations, proposed deployment approach | ⬜ | stub only |
| 6 | Short architecture explanation (decisions, alternatives, guarantees, limits) | 🟡 | ADRs `docs/sdd/decisions/`; consolidated `docs/ARCHITECTURE.md` ⬜ |
| 7 | Demo walkthrough (main workflow + selected failure/concurrency scenarios) | ⬜ | |
| 8 | Committed development harness + AI usage note | ✅ | `CLAUDE.md`, `.claude/`, `docs/sdd/`, `scripts/check.sh`, `docs/ai-usage.md` |
| 9 | Reproducible evaluations of search and assistant (deterministic vs model-backed separated) | ⬜ | |

Per-story status lives in the traceability table of each spec in `docs/sdd/specs/`.
