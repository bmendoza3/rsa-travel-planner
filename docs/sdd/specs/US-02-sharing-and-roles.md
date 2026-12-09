# US-02 — Share a trip with appropriate access

Status: implemented
Cafés (complexity): ☕☕ planned (4 pts)
Parent / slice: none
PRD source: docs/assignment/prd.md#us-02--share-a-trip-with-appropriate-access

## Intent
The organizer adds existing users as editors or viewers; access is enforced centrally for every request (and later for SSE and MCP-facing calls).

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 1 | 9 behaviors but tightly related → counted 1–2; scored 2 |
| Channels | 0 | REST now; the same dependency is reused later |
| State & concurrency | 1 | DB invariants |
| External integration & failures | 0 | none |
| Data migration | 0 | table exists from US-01 |
| Security surface | 2 | authz matrix (BOLA/BFLA), reused across channels |
| **Total → cafés** | 5 → ☕☕☕ | single slice |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Add member | Organizer `POST /api/trips/{id}/members {email, role}` with role `editor`\|`viewer` → 201 with the member. |
| B2 | Role cannot be organizer | `role=organizer` or unknown role → 422 (the organizer is the creator; transfer is out of scope). |
| B3 | Only organizers manage | Editor/viewer calling add/change/remove → 403; non-member → 404. |
| B4 | Unknown user | Email not in `users` → 404 `USER_NOT_FOUND` (enumeration accepted: organizer-only, closed demo). |
| B5 | Duplicate | Adding an existing member → 409. |
| B6 | Change role | Organizer `PATCH /members/{userId} {role}` → 200; takes effect on the very next request. |
| B7 | Remove member | Organizer `DELETE /members/{userId}` → 204; the removed user gets 404 afterwards. |
| B8 | Organizer protected | The organizer cannot be demoted or removed → 409. |
| B9 | Members visible to members | Any member `GET /members` → list of `{userId, displayName, email, role}`; non-member → 404. |
| B10 | Capability matrix | A single capability→minimum-role table (`view`=viewer, `plan`=editor, `book`=editor, `document`=editor, `manage`=organizer) is the only source of truth; a parametrized test asserts it for each (role × capability) and is extended as endpoints appear. |

## Failure modes & guarantees
- Role changes are transactional; no request can observe a half-applied change.
- Guarantee: a user who is not a member can never read trip data or documents, on any channel that goes through `require_trip_role`.

## Interfaces touched
`POST|GET /api/trips/{id}/members`, `PATCH|DELETE /api/trips/{id}/members/{userId}`; dependency `require_trip_role(capability)`.

## Security (from docs/sdd/security.md)
| Threat (OWASP ref) | Control | Test |
|--------------------|---------|------|
| API1 BOLA | `require_trip_role` on every trip route; 404 for non-members | B3, B7, B9 |
| API5 BFLA | capability matrix; viewer/editor cannot manage | B3, B10 |
| API3 property-level | role enum restricted; organizer not assignable | B2 |
| API6 sensitive flows | removal is immediate (no cached grants) | B7 |

## Assumptions / Ambiguities
- Participants must already exist (seeded users); no invitation flow (PRD allows simplification).
- Single organizer per trip.

## Test plan
Pytest with real Postgres; matrix parametrized over roles (organizer/editor/viewer/non-member) × endpoints.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
| Organizer can give view or edit access | B1, B6 | `test_b1_*`, `test_b6_*` | DONE |
| Editors plan; viewers cannot change/book/generate | B3, B10 | `test_b3_*`, `test_b10_capability_matrix` (matrix grows with each endpoint) | PARTIAL (plan/book/document endpoints come in later slices) |
| Participants read trip info | B9 | `test_b9_*` | DONE (documents: US-10) |
| Nonparticipants cannot access | B3, B7, B9 | `test_b3_non_member_*`, `test_b7_*`, `test_b9_*` | DONE (documents: US-10) |
| Permissions apply beyond visible controls | B10 (+ SSE/MCP slices) | direct HTTP matrix tests | PARTIAL (SSE and MCP pending) |
