# US-06 — Edit without silently losing changes

Status: implemented
Cafés (complexity): ☕☕☕ planned (6 pts)
Parent / slice: builds on the version mechanism of US-04
PRD source: docs/assignment/prd.md#us-06--edit-without-silently-losing-changes

## Intent
When several people edit a trip, no previously saved change is lost silently; each participant can tell whether their change was saved; whoever hits a conflict understands what happened and can resolve it; permissions and trip consistency are preserved. Strategy (ADR 0001 #6): optimistic concurrency per trip (`version`, `ETag`/`If-Match`).

## Complexity score
| Factor | 0-2 | Why |
|--------|-----|-----|
| Behaviors | 2 | 10 behaviors |
| Channels | 0 | REST |
| State & concurrency | 2 | real concurrent writers |
| External integration & failures | 0 | none |
| Data migration | 0 | tables from US-04 |
| Security surface | 1 | authz must precede conflict disclosure |
| **Total → cafés** | 5 → ☕☕☕ | single slice |

## Behaviors
| ID | Behavior | Given / When / Then |
|----|----------|---------------------|
| B1 | Explained conflict | A mutation with a stale `If-Match` → 409 `VERSION_CONFLICT`; `details` = `{yourVersion, currentVersion, changesSince[], current{trip, items}}`; nothing is changed. |
| B2 | Who changed what | `changesSince[]` lists each later change: `version`, `action`, `summary`, `at`, `actor{userId, displayName}` (no emails); capped at 50 with `truncated`. |
| B3 | Saved or not is explicit | Success returns the new `tripVersion` + `ETag`; a conflict is a distinct error code; a request that fails for another reason never advances the version. |
| B4 | Resolution | After a conflict the client retries against `currentVersion` and succeeds; the first writer's change is preserved. |
| B5 | Real concurrency: one winner | N simultaneous mutations holding the same version → exactly one succeeds, the rest get 409; the final state equals the winner's change only. |
| B6 | No lost updates under retry | N concurrent writers that retry after each conflict all eventually succeed; final itinerary has all N items, contiguous positions, version advanced exactly N times, one audit row per version. |
| B7 | All mutations are guarded | Stale version is rejected for add, remove, reorder and trip update alike. |
| B8 | Trip update | Organizer `PATCH /api/trips/{id}` (partial: name, destinations, startsOn, endsOn, budget) with `If-Match` → 200 with new version; same validation as create (including merged date order); empty body → 422; server-owned fields ignored. |
| B9 | Permissions precede conflicts | A viewer with a stale version gets 403 and an outsider 404 — the conflict details (which include trip content) are never disclosed to them; editors cannot `PATCH` the trip (403). |
| B10 | Audit completeness | Every successful mutation, including `PATCH`, has exactly one `trip_changes` row with consecutive versions. |

## Failure modes & guarantees
- Guarantee: a saved change is never overwritten by a writer who did not see it; conflicts are detected by a database-level conditional update, not by application checks.
- Limit: conflicts are resolved by a person (no automatic merge); two editors touching different items still conflict (per-item versions are the documented evolution).

## Interfaces touched
`PATCH /api/trips/{id}`; conflict body on all mutating routes; `trip_changes` read.

## Security (from docs/sdd/security.md)
| Threat (OWASP ref) | Control | Test |
|--------------------|---------|------|
| API1/API5 | authorization runs before the version check | B9 |
| API3 | PATCH ignores server-owned fields; actor shown by display name only | B2, B8 |
| API4 | `changesSince` capped | B2 |

## Assumptions / Ambiguities
- Only the organizer edits trip metadata (PRD: organizer "can edit it"); editors plan the itinerary.
- Reading the conflict body requires being a member (same as reading the itinerary).

## Test plan
Pytest with real PostgreSQL; concurrency tests use real threads against one app with a barrier so requests overlap.

## Traceability
| PRD criterion | Behavior(s) | Test(s) | Status |
|---------------|-------------|---------|--------|
| Concurrent edits do not silently discard saved changes | B5, B6, B7 | `test_b5_*`, `test_b6_*` (real threads + barrier), `test_b7_*` (4 mutations); sabotage-checked | DONE |
| Each participant can tell whether their change was saved | B3 | `test_b3_*` | DONE |
| Affected participant can understand and resolve | B1, B2, B4 | `test_b1_b2_*`, `test_b4_*` (UI to present it: frontend slice) | DONE (API) |
| Conflict handling preserves permissions and consistency | B6, B9, B10 | `test_b6_*`, `test_b9_*`, `test_b10_*` | DONE |

## Outcome notes
- Verification by sabotage: removing `Trip.version == expected` from the guarded UPDATE makes 9 tests fail (incl. the simultaneous-writers test); restoring it passes all 24. The concurrency tests were also run 8 times in a row without flakiness.
- Refactor during this slice: serializers moved to `travel/serializers.py` and the guard to `travel/services/versioning.py` (shared by trip update, itinerary mutations and the conflict explanation).
