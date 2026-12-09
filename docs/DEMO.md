# Demo walkthrough

Setup: `cp .env.example .env`, set `JWT_SECRET`, and for the failure scenarios set `MOCK_CONTROL_ENABLED=true`;
then `docker compose up --build` and open http://localhost:8080. Users: ana (organizer), beto (editor),
carla (viewer), dan (outsider); password `demo-password`.

Every scenario below is also an automated test (named in brackets), so it can be shown without the UI:
`scripts/check.sh` or the individual `pytest` command.

## A. Main workflow (UI)

1. Log in as **ana**, create a trip (name, destination, dates, budget in USD).
2. *Search* tab: search accommodation / transport (origin required) / activity; compare offers (USD, `validUntil`).
   If a supplier is down, you get `partial` with a warning and the other supplier's results [`test_us03b`].
3. Add offers to the itinerary; reorder; see the budget bar and any issues (gaps, overlaps, expired prices).
4. *Sharing*: add **beto** as editor and **carla** as viewer. Log in as carla: everything is visible, nothing editable;
   **dan** gets 404 for the trip [`test_us02_members`, authz matrix].
5. *Bookings*: review (price changes need explicit acceptance), checkout; statuses move submitting → pending → confirmed.
6. *Documents*: generate the trip document (async job; status updates live); download the PDF.
7. *Assistant*: ask "does it fit the budget?" — answers cite tool results; asking it to book is refused [`e2e/test_assistant`, evals].

## B. Concurrency

Open the same trip as ana and beto in two browsers. Both edit; the second save returns **409 VERSION_CONFLICT**
with what changed and the current state; the UI explains it and lets the user re-apply [`test_us06*`,
`frontend/src/ui.test.tsx`]. The live indicator shows both sessions receiving events without refresh [`test_us09c`].

## C. Provider failures (needs `MOCK_CONTROL_ENABLED=true`)

Control calls go to the mock directly (`http://localhost:4010`):

```bash
# 1. response lost after the provider recorded the booking → local status "unknown", never "failed"
curl -X PUT localhost:4010/_control/bookings -H 'content-type: application/json' -d '{"behavior":"lose_response"}'
#    checkout in the UI → booking shows "unknown"; reset behavior, press "refresh" (or wait for the
#    reconcile job) → it resolves via GET /bookings/by-reference, with NO second booking [`test_us08_recovery`]
curl -X PUT localhost:4010/_control/bookings -H 'content-type: application/json' -d '{"behavior":"ok"}'

# 2. provider confirms later (pending → confirmed)
curl -X PUT localhost:4010/_control/bookings -H 'content-type: application/json' -d '{"outcome":"pending"}'
curl -X POST localhost:4010/_control/bookings/resolve -H 'content-type: application/json' -d '{"outcome":"confirmed"}'

# 3. one supplier unavailable during search → partial results + warning
curl -X PUT localhost:4010/_control/suppliers/<providerId> -H 'content-type: application/json' -d '{"mode":"unavailable"}'
```

Double click on checkout or retrying the request never creates a second provider booking (same
`Idempotency-Key`) [`test_us07d_checkout`].

## D. Document integrity

Delete or corrupt the stored file in the `storage` volume → download returns **409 DOCUMENT_FILE_INVALID**,
the document becomes `failed`, and *retry* regenerates it from the same frozen snapshot [`test_us10`].

## E. Security abuse cases

Forged/expired token → 401; viewer write → 403; outsider → 404; oversized body → 413; MCP tool called with
another user's trip id → denied; prompt-injection text inside provider data is treated as data
[authz matrix tests, `mcp/tests`, assistant tests].
