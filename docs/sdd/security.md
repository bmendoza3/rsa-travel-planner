# Security baseline (OWASP)

Every spec fills its **Security** section from this checklist; every item is either covered by a named test or marked `ACCEPTED RISK` with reason. References: OWASP API Security Top 10 (2023), OWASP Top 10 for LLM Applications (2025), OWASP ASVS (L1 as target, selected L2 items for authz/session/logging).

## API Security Top 10 → project rules

| Risk | Rule here | Test evidence |
|------|-----------|---------------|
| API1 Broken object-level authz | Every trip/document/booking/job access checks membership of the *acting user*; a bare id grants nothing. Non-members get 404 (not 403) to avoid existence leaks. | Per-endpoint matrix test: role × endpoint × (member/non-member) |
| API2 Broken authentication | Test identities via signed tokens (JWT/opaque) validated server-side; no identity from client-supplied headers/body. | Forged/expired/missing token tests |
| API3 Broken object-property authz | Response/request schemas explicit (no mass assignment); role & owner fields not client-writable. | Extra-field rejection tests |
| API4 Unrestricted resource consumption | Pagination caps, body-size limits, timeouts, per-user rate limits, bounded job queue, LLM iteration/token caps. | Limit tests |
| API5 Broken function-level authz | Viewer cannot call editor/organizer functions on any channel (REST, SSE, MCP). | Same role matrix, incl. MCP + SSE |
| API6 Unrestricted sensitive business flows | Booking requires explicit action + idempotency; document generation de-duplicated and rate limited. | Duplicate/replay tests |
| API7 SSRF | Provider base URL from config only; never from user input; no user-controlled URL fetches. | Config-only test |
| API8 Security misconfiguration | Strict CORS allowlist, security headers, no debug in prod, no default secrets, errors don't leak stack traces. | Header/config tests |
| API9 Improper inventory | One versioned API surface, OpenAPI generated for our API; no stray endpoints. | Route inventory test |
| API10 Unsafe consumption of APIs | Provider responses validated against the contract schema; treated as untrusted; timeouts/retries bounded. | Malformed-response fault tests |

## LLM / MCP specific (OWASP LLM Top 10)

| Risk | Rule |
|------|------|
| LLM01 Prompt injection (incl. indirect via provider text/trip notes) | Tool results are data, never instructions; no write tools exist, so injection cannot cause mutations. Eval: adversarial trip/offer text. |
| LLM02 Sensitive info disclosure | Tools return only what the acting user may see; secrets never in prompts or logs. |
| LLM05 Improper output handling | Assistant output rendered as text/escaped (no raw HTML); never executed. |
| LLM06 Excessive agency | MCP exposes read-only tools only; test asserts the tool list has no mutating tool. User identity bound per session, not model-chosen. |
| LLM10 Unbounded consumption | Max tool iterations, max tokens, timeout, per-user quota. |

## ASVS-driven basics

- Input validation at the boundary (typed schemas, allowlists); parameterized queries only (ORM/bind params).
- Passwords/secrets: none stored in app code; config via env; `.env` ignored; secrets scanning in the gate.
- Logging: structured, with request/correlation id; **never** log tokens, keys, or PII; audit-log permission denials and booking state changes.
- Files: generated documents stored outside web root, served only through an authorized endpoint; filenames server-generated (no path traversal); content hash verified.
- Dependencies: pinned via lockfile; audited in the gate.
- Errors: uniform error shape with `requestId`; no internals leaked.

## Gate (see scripts/check.sh)

Static: `ruff` security rules + `bandit`; dependencies: `pip-audit`; secrets: `gitleaks` (if installed). Dynamic: the authorization matrix and abuse-case tests above run in the normal test suite.
