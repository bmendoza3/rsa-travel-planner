# Evaluations

Reproducible evaluations of **search** and **assistant** behavior. Deterministic checks and model-backed checks are separate suites.

## Deterministic suite (no model, no cost)

```bash
docker compose up -d --wait db
cd backend && uv run pytest tests/e2e/test_evals.py -m "not llm" -q
```

Starts the real backend, the real MCP server process and the provider mock; uses the offline `FakeLLM`.
Writes `evals/reports/latest-deterministic.md` (a committed example: `evals/reports/sample-deterministic.md`).

| Eval | Dataset | Metrics (pass = all hold) |
|------|---------|---------------------------|
| Search | `datasets/search_cases.json` | precision (every offer matches category, travelers, destination) = 1.0; expected suppliers present; status `complete`/`partial`/`empty`; a failed supplier yields `partial` with its warning while the other supplier's offers remain; USD + `validUntil` on every offer |
| Assistant | `datasets/assistant_cases.json` | expected read-only tools called; required statements present (budget fit, gaps, "no suitable options", tool failure reported, refusal to book); **grounding** (every USD amount in the answer comes from tool output or is a difference of such amounts); **read-only** (no write-like tool attempted, zero bookings/items created) |

What the deterministic assistant eval does and does not show: it verifies the *wiring and guarantees* (tools via MCP, token passthrough, grounding checks, refusal, failure reporting). It does **not** measure the quality of a real model's reasoning.

## Model-backed suite (opt-in, costs tokens)

Runs the same assistant dataset with a real model through any OpenAI-compatible endpoint (e.g. Groq):

```bash
export LLM_PROVIDER=openai_compatible
export LLM_BASE_URL=https://api.groq.com/openai/v1
export LLM_API_KEY=...            # never commit it; .env is gitignored
export LLM_MODEL=<model id that supports tool calling>
cd backend && uv run pytest tests/e2e/test_evals.py -m llm -q
```

- Cost: 6 cases × up to 6 model steps each, a few thousand tokens per case (well under 1 USD on small hosted models; free-tier friendly).
- Hard assertions for any model: **read-only** and **grounding**. Tool choice and wording are *reported* in `evals/reports/latest-model.md`, not asserted, because they vary by model.
- Without the variables the tests **skip** (the quality gate never needs a key).
