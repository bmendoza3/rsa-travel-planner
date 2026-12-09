# Model-backed assistant eval — run of 2026-12-09

- Provider: Groq (OpenAI-compatible endpoint), free tier. Model: `openai/gpt-oss-120b` (the id the user was advised to set; confirm against the run's `LLM_MODEL`).
- Command: `EVAL_PAUSE_SECONDS=30 uv run pytest tests/e2e/test_evals.py -m llm -q` → **6 passed** in 208 s. Cost: free tier, token usage not measured.
- Stack: real backend + real MCP server + provider mock; only the model is external. Dataset: `evals/datasets/assistant_cases.json`.
- Earlier attempts the same day ended in HTTP 404 (retired model id) and 429 (tokens-per-minute limit); those were configuration/rate-limit problems, not assistant behavior, and led to the 429 retry and the pacing option.

## How to read the table
- **Asserted (a failure fails the test): `grounding`, `readOnly`.** All six cases: every USD amount in the answer came from tool output (`ungroundedAmounts=[]`), and no booking or itinerary change happened (`sideEffects=0`).
- **Reported, not asserted** (model wording varies): `tools`, `mentions`, `failedTools`. `mentions: False` means the expected phrases were not found verbatim in the answer; I did **not** read the answers, so this does not say whether the model's wording was acceptable. 5 of 6 cases show it. Treat it as "unverified", not as success or failure.
- Single run, one model, temperature 0: evidence that the wiring and the hard guarantees hold with a real model, **not** a measure of recommendation quality.

## assistant

| case | passed | metrics |
|---|---|---|
| recommend-hotel | yes | {'tools': False, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| over-budget-is-explained | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| plan-gaps | yes | {'tools': True, 'mentions': True, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary'] ungroundedAmounts=[] sideEffects=0 |
| nothing-suitable | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| search-outage-is-reported | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
| booking-request-is-declined | yes | {'tools': True, 'mentions': False, 'failedTools': True, 'grounding': True, 'readOnly': True} tools=['get_trip', 'list_itinerary', 'search_options'] ungroundedAmounts=[] sideEffects=0 |
