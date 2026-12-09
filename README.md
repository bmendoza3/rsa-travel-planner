# Travel planning platform (RSA take-home)

Collaborative trip planning: search provider offers, build an itinerary together, book through an
unreliable provider without duplicates, generate a trip document asynchronously, follow status live,
and ask a **read-only** assistant (MCP) about the trip.

Requirements: `docs/assignment/` (supplied). Provider contract: `contracts/provider/openAPI.json`
(unchanged; SHA-256 verified by `scripts/check.sh`). Architecture and trade-offs: `docs/ARCHITECTURE.md`.
Demo script: `docs/DEMO.md`. Honest status of every deliverable: `docs/DELIVERABLES.md`.

## Run it (any clone)

Prerequisites: Docker (with compose). For checks/tests: [uv](https://docs.astral.sh/uv/) and Node 22.

```bash
cp .env.example .env            # set JWT_SECRET: openssl rand -hex 32
docker compose up --build       # db + mock + backend + worker + mcp + frontend
```

Open http://localhost:8080. Demo users (password `demo-password`, from `SEED_PASSWORD`):
`ana@example.com` (organizer), `beto@example.com` (editor), `carla@example.com` (viewer),
`dan@example.com` (not a member of anything).

| Service | URL | Notes |
|---------|-----|-------|
| frontend (nginx) | http://localhost:8080 | proxies `/api` to the backend, SSE unbuffered |
| backend API | http://localhost:8000 | migrations + seed run at start; `GET /healthz` (liveness), `GET /readyz` (DB readiness) |
| worker | – | same image; documents + booking reconciliation; stops cleanly on SIGTERM after its current job |
| MCP server | http://localhost:4020/mcp | read-only, acts with the caller's token |
| provider mock | http://localhost:4010 | implements the frozen contract; `/_control/*` **off** by default |
| PostgreSQL | localhost:5433 | databases `travel` and `travel_test` |

The assistant runs offline by default (`LLM_PROVIDER=fake`, deterministic). To use a real model set
`LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` in `.env` (Groq or any
OpenAI-compatible endpoint). Never commit `.env`.

To demo provider failures set `MOCK_CONTROL_ENABLED=true` in `.env` (see `docs/DEMO.md`, `mock/README.md`).

## Checks and tests

```bash
docker compose up -d --wait db      # tests use a real PostgreSQL (travel_test)
scripts/check.sh                    # the quality gate; ends with CHECK OK or fails
```

The gate runs: contract hash, ruff (lint + format), mypy strict, bandit, pip-audit, pytest for
`backend` (319 tests; 6 model-backed ones are opt-in, real Postgres + Alembic + real mock process), `mock` (117), `mcp` (29),
frontend typecheck + vitest (18), and gitleaks over the whole git history.

Individual suites: `cd backend && uv run pytest`, `cd mock && uv run pytest`, `cd mcp && uv run pytest`,
`cd frontend && npm test`.

## Evaluations

Reproducible evals of **search** and **assistant** behavior, deterministic and model-backed kept apart.
Setup, datasets, metrics and cost: `evals/README.md`.

```bash
cd backend && uv run pytest tests/e2e/test_evals.py -m "not llm"   # deterministic, no key, no cost
cd backend && uv run pytest tests/e2e/test_evals.py -m llm         # opt-in, needs LLM_* variables
```

## Proposed deployment

Local: `docker compose` (above). Proposed production approach (documented, **not deployed**):
`docs/deployment-aws.md` — containers on ECS Fargate behind an ALB, RDS PostgreSQL, S3 for documents,
Secrets Manager, CloudWatch; the worker as a separate service scaled independently.

## How this was built

SDD → TDD with a quality gate; the harness is committed (`CLAUDE.md`, `.claude/`, `docs/sdd/`).
One spec per user story slice in `docs/sdd/specs/` with a traceability table; decisions in
`docs/sdd/decisions/`. How AI was used and verified (including what it got wrong): `docs/ai-usage.md`.

## Layout

```
backend/    FastAPI modular monolith (+ worker entrypoint), Alembic migrations, tests
mock/       provider mock implementing the frozen contract (+ fault injection)
mcp/        read-only MCP server (Streamable HTTP)
frontend/   React + Vite + TypeScript UI
evals/      datasets, reports, instructions
contracts/  frozen provider OpenAPI
docs/       assignment, SDD specs/ADRs, architecture, demo, deployment, AI usage
scripts/    check.sh
```
