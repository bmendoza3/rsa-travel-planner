---
description: OWASP review of a spec or the current diff (e.g. /security docs/sdd/specs/US-02-*.md)
argument-hint: <spec path or "diff">
---
Review **$ARGUMENTS** against `docs/sdd/security.md` (API Top 10, LLM Top 10, ASVS basics).

1. For each applicable risk, state the control and point to the test proving it (file:line). Missing → propose the abuse-case test.
2. Check authorization on every channel (REST, SSE, MCP tools, file download) for viewer/editor/organizer/non-member.
3. Report findings ranked by severity; mark gaps as `FIX` or `ACCEPTED RISK` (needs user approval). Do not mark anything covered without running the test.
