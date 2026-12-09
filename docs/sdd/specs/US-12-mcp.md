# US-12 — Read-only MCP server with the acting user's permissions

Status: implemented
Cafés: ☕☕☕ (behaviors 2 · channels MCP+REST 1 · authz multi-channel 2 · external (backend) failures 1 = 6)
PRD: US-12 (also enables US-11)
Decision: ADR 0001 #26 (separate process, Streamable HTTP, tools do read-only calls to the backend REST API with the caller's token).

## Behaviors
| ID | Behavior | Then |
|----|----------|------|
| B1 | Capabilities | The server exposes exactly: `get_trip`, `list_itinerary`, `get_budget`, `list_bookings`, `get_document_status`, `search_options`; all annotated `readOnlyHint`. No tool creates/changes itinerary items or bookings. |
| B2 | Read-only by construction | The only backend requests the server can make are `GET` on five trip read paths and `POST …/search` (provider search; non-mutating). Any other method/path is refused before it leaves the process. |
| B3 | Acting user's identity | Every call forwards the **caller's** `Authorization: Bearer` header from the MCP request; the server holds no credentials of its own. Concurrent callers never share tokens. Missing/invalid header → tool error, no backend call. |
| B4 | Authorization is the backend's | A trip id alone grants nothing: backend 404/403/401 are surfaced as safe tool errors (not-found/forbidden/unauthenticated) without leaking backend detail. |
| B5 | Input safety | `trip_id` must be a UUID (rejected before any request — no path injection); search arguments are validated (category enum, ISO dates, travelers 1–20). |
| B6 | Bounded output | Search results are capped (20 offers, `truncated: true`) and every request has a timeout. |
| B7 | Failures are explicit | Backend timeouts/5xx/429 become tool errors saying the data is unavailable — never an empty successful result. |

## Security
OWASP API1/API5 (authz per call, no confused deputy: the user's token, not a service token), LLM06 excessive agency (read-only), API4 (caps/timeouts), input validation. Tokens never logged.

## Traceability
| PRD criterion | Behaviors | Tests | Status |
|---------------|-----------|-------|--------|
| Read-only capabilities incl. option search & trip information | B1, B2 | `mcp/tests/test_server.py` | DONE |
| Tool access tied to acting user; trip id alone insufficient | B3, B4 | same + `backend/tests/e2e` | DONE |
| MCP layer exposes no modification/booking | B1, B2 | same | DONE |
| Built-in assistant discovers/invokes via MCP | (US-11) | `backend/tests/e2e` | see US-11 |
