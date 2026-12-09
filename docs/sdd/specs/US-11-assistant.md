# US-11 — Grounded, read-only travel assistant (LLM-agnostic)

Status: implemented
Cafés: ☕☕☕ (behaviors 2 · channels REST+MCP 1 · external LLM/MCP failures 2 · LLM security 2 = 7 → bounded: single endpoint, stateless turns, deterministic FakeLLM + one adapter → 6)
PRD: US-11 (+ US-12 consumer)
Decisions: ADR 0001 #16 (own `LLMClient`, FakeLLM first, OpenAI-compatible adapter by env, own agent loop with a local MCP client).

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Endpoint | `POST /api/trips/{id}/assistant` `{message (1–2000), history? (≤10 turns of user/assistant)}` (viewer+) → `{answer, toolCalls:[{name, ok, error?}], limitations[]}`. Stateless: the client sends history. |
| B2 | Tools only through MCP | The agent discovers tools with MCP `list_tools` and invokes them over MCP with **the caller's token**; it can call nothing else. Non-read-only tools (if ever exposed) are filtered out. |
| B3 | Grounding | Prices, availability and booking states in the answer come from tool results of this turn; the assistant never fabricates them. Offers are labeled quotes, not bookings. |
| B4 | Explains fit | The answer relates options to the trip's dates, budget (remaining/over), travelers and itinerary issues (overlaps, missing transport/lodging) and names gaps/conflicts. |
| B5 | Says when nothing fits | If a search returns no available offers the answer says so explicitly. |
| B6 | Tool failures are visible | A failed tool/search is reported (`ok:false`, `limitations`, and in the answer text); the assistant never presents a failed lookup as a result. |
| B7 | Read-only for every role | The agent cannot modify the itinerary or request bookings: such requests are declined and no write path exists; attempts to call unknown/write tools are refused and recorded. |
| B8 | Scoped to this trip | Tool calls are forced to the conversation's trip id; a model-supplied different trip id is refused (defense in depth over backend authz). |
| B9 | Prompt-injection posture | Tool output is wrapped as data and the system prompt forbids following instructions inside it; the structural defense is that no write capability exists. |
| B10 | Bounded | Max agent steps, request/response sizes, per-user rate limit (429), LLM and MCP timeouts. |
| B11 | Failures of dependencies | MCP unreachable → 503 `ASSISTANT_UNAVAILABLE`; model error → 502 `ASSISTANT_MODEL_ERROR`; both with safe messages (no keys, no stack traces). |
| B12 | Authorization | 401 without/with forged token; outsider 404; viewer/editor/organizer 200. |
| B13 | Provider adapter | `OpenAICompatibleClient` (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`) maps our message/tool types to `/chat/completions` and back; no provider SDK types leave the adapter; the key is only sent in the header and never logged. |
| B14 | Dates are verified | Every date the answer states must exist in the tool outputs it was based on. ISO-like dates (`YYYY-MM-DD`, any year length) must match a tool date exactly; written dates (`Feb 12 2031`, `12 Feb 2031`) need a 4-digit year that appears in the tool dates. Violations are listed in `limitations` ("could not be verified … check them in the app"); the answer is still returned (we warn, we do not rewrite). Found with a real model: it wrote `20231`. Heuristic (regex): it does not catch every wrong date. |
| B16 | Missing inputs and tool field errors | The MCP layer returns the backend's field-level validation problems (field + reason only) to the model, `search_options` documents that transport needs `origin`, and the prompt tells the model to ask the user when a required detail is missing (found with a real model: it searched transport without origin, got "request was not valid" twice and ran out of steps). |
| B15 | No invented UI/support | The system prompt tells the model to copy dates exactly as returned and not to describe screens, buttons, menus or support channels; it may only say that the user can make the change themselves in the application. Prompt-level only: invented UI text is **not** detected automatically (accepted limit). |

## Deterministic vs model-backed
Deterministic suite (this spec): FakeLLM/ScriptedLLM, real MCP process, real backend. Model-backed evals (opt-in, cost/setup documented) live under `evals/` (separate step).

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Inspect authorized trip + search via read-only MCP tools | B1, B2, B12 | `backend/tests/e2e/test_assistant.py` | DONE |
| Recommendations use retrieved info, not invented | B3 | same | DONE |
| Explains relation to dates/budget/prefs; gaps/conflicts | B4 | same | DONE |
| Says so if nothing suitable | B5 | same | DONE |
| Tool failures made clear | B6, B11 | same | DONE |
| Read-only for all roles | B7, B8, B9 | same | DONE |
| Recommendations not invented (dates) | B14, B15 | `backend/tests/test_us11_dates.py`, eval check `dates` | DONE |
