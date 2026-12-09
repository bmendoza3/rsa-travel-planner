"""US-06 — concurrent edits. B-ids map to docs/sdd/specs/US-06-concurrent-edits.md."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import EMAILS, login, make_trip


def itinerary(client, headers, tid):
    return client.get(f"/api/trips/{tid}/itinerary", headers=headers)


def version(client, headers, tid):
    return itinerary(client, headers, tid).json()["tripVersion"]


def match(headers, v):
    return {**headers, "If-Match": f'"{v}"'}


def activities(client, headers, tid, n):
    body = {
        "category": "activity",
        "travelers": 2,
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-12",
    }
    r = client.post(f"/api/trips/{tid}/search", json=body, headers=headers)
    return [o["id"] for o in r.json()["offers"]][:n]


def add(client, headers, tid, offer_id, v):
    return client.post(
        f"/api/trips/{tid}/itinerary/items", json={"offerId": offer_id}, headers=match(headers, v)
    )


@pytest.fixture
def tid(client, ana, beto, carla):
    trip = make_trip(client, ana, destinations=["Lisbon"])
    for who, role in (("beto", "editor"), ("carla", "viewer")):
        client.post(
            f"/api/trips/{trip['id']}/members",
            json={"email": EMAILS[who], "role": role},
            headers=ana,
        )
    return trip["id"]


# ---- B1-B4 explained conflict and resolution ------------------------------------------
def test_b1_b2_conflict_explains_what_changed_and_who_did_it(client, ana, beto, tid):
    a, b = activities(client, ana, tid, 2)
    stale = version(client, beto, tid)
    assert add(client, ana, tid, a, stale).status_code == 201

    r = add(client, beto, tid, b, stale)
    assert r.status_code == 409 and r.json()["code"] == "VERSION_CONFLICT"
    d = r.json()["details"]
    assert d["yourVersion"] == stale and d["currentVersion"] == stale + 1
    (change,) = d["changesSince"]
    assert change["version"] == stale + 1 and change["action"] == "itinerary.item_added"
    assert change["actor"]["displayName"] == "Ana (organizer)" and change["at"]
    assert "email" not in json.dumps(d["changesSince"]) and "@" not in json.dumps(d["changesSince"])
    assert d["current"]["trip"]["version"] == stale + 1
    assert [i["offerId"] for i in d["current"]["items"]] == [a]
    assert d["truncated"] is False


def test_b3_conflict_changes_nothing_and_success_reports_the_new_version(client, ana, beto, tid):
    a, b = activities(client, ana, tid, 2)
    v = version(client, ana, tid)
    ok = add(client, ana, tid, a, v)
    assert (
        ok.status_code == 201
        and ok.json()["tripVersion"] == v + 1
        and ok.headers["ETag"] == f'"{v + 1}"'
    )
    add(client, beto, tid, b, v)  # stale -> conflict
    assert version(client, ana, tid) == v + 1
    assert len(itinerary(client, ana, tid).json()["items"]) == 1


def test_b3_unrelated_failures_do_not_advance_the_version(client, ana, tid):
    v = version(client, ana, tid)
    bad = client.post(
        f"/api/trips/{tid}/itinerary/items",
        json={"offerId": "urban-stays.accommodation.atlantis.2031-02-10.2031-02-12.t2"},
        headers=match(ana, v),
    )
    assert bad.status_code == 422
    assert version(client, ana, tid) == v


def test_b4_resolution_retry_against_current_version_keeps_both_changes(client, ana, beto, tid):
    a, b = activities(client, ana, tid, 2)
    stale = version(client, beto, tid)
    add(client, ana, tid, a, stale)
    conflict = add(client, beto, tid, b, stale)
    current = conflict.json()["details"]["currentVersion"]
    assert add(client, beto, tid, b, current).status_code == 201
    assert [i["offerId"] for i in itinerary(client, ana, tid).json()["items"]] == [a, b]


# ---- B7 every mutation is guarded -----------------------------------------------------------------------
@pytest.mark.parametrize("mutation", ["add", "remove", "reorder", "patch"])
def test_b7_stale_version_is_rejected_for_every_mutation(client, ana, tid, mutation):
    a, b = activities(client, ana, tid, 2)
    first = add(client, ana, tid, a, version(client, ana, tid)).json()["item"]["id"]
    stale = version(client, ana, tid)
    client.patch(f"/api/trips/{tid}", json={"name": "Renamed"}, headers=match(ana, stale))  # bumps
    current = version(client, ana, tid)
    assert current == stale + 1
    requests = {
        "add": lambda: add(client, ana, tid, b, stale),
        "remove": lambda: client.delete(
            f"/api/trips/{tid}/itinerary/items/{first}", headers=match(ana, stale)
        ),
        "reorder": lambda: client.put(
            f"/api/trips/{tid}/itinerary/order",
            json={"itemIds": [first]},
            headers=match(ana, stale),
        ),
        "patch": lambda: client.patch(
            f"/api/trips/{tid}", json={"name": "Again"}, headers=match(ana, stale)
        ),
    }
    r = requests[mutation]()
    assert r.status_code == 409 and r.json()["code"] == "VERSION_CONFLICT"
    assert version(client, ana, tid) == current
    assert len(itinerary(client, ana, tid).json()["items"]) == 1
    assert client.get(f"/api/trips/{tid}", headers=ana).json()["name"] == "Renamed"


# ---- B5 / B6 real concurrency ----------------------------------------------------------------------------------
def run_concurrently(app, tasks):
    barrier = threading.Barrier(len(tasks))

    def runner(task):
        client = TestClient(app)  # no lifespan: engine stays shared and alive
        barrier.wait()
        return task(client)

    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        return list(pool.map(runner, tasks))


def test_b5_simultaneous_writers_with_the_same_version_one_wins(settings, db, client, ana, tid):
    offers = activities(client, ana, tid, 4)
    v = version(client, ana, tid)
    app = client.app
    results = run_concurrently(app, [lambda c, o=o: add(c, ana, tid, o, v) for o in offers])
    codes = sorted(r.status_code for r in results)
    assert codes == [201, 409, 409, 409], codes
    assert all(r.json()["code"] == "VERSION_CONFLICT" for r in results if r.status_code == 409)
    items = itinerary(client, ana, tid).json()
    assert len(items["items"]) == 1 and items["tripVersion"] == v + 1


def test_b6_retrying_writers_all_succeed_without_lost_updates(settings, db, client, ana, tid):
    offers = activities(client, ana, tid, 5)
    app = client.app

    def writer(offer):
        def task(c):
            for _ in range(30):
                v = version(c, ana, tid)
                r = add(c, ana, tid, offer, v)
                if r.status_code == 201:
                    return r
                assert r.status_code == 409, r.text
            raise AssertionError("writer starved")

        return task

    start = version(client, ana, tid)
    results = run_concurrently(app, [writer(o) for o in offers])
    assert all(r.status_code == 201 for r in results)
    data = itinerary(client, ana, tid).json()
    assert sorted(i["offerId"] for i in data["items"]) == sorted(offers)
    assert sorted(i["position"] for i in data["items"]) == [1, 2, 3, 4, 5]
    assert data["tripVersion"] == start + 5
    rows = (
        db.execute(
            text("SELECT version FROM trip_changes WHERE trip_id=:t ORDER BY version"), {"t": tid}
        )
        .scalars()
        .all()
    )
    assert rows == list(range(start + 1, start + 6))


# ---- B8 trip update ----------------------------------------------------------------------------------------------------------
def patch(client, headers, tid, body, v=None):
    v = version(client, headers, tid) if v is None else v
    return client.patch(f"/api/trips/{tid}", json=body, headers=match(headers, v))


def test_b8_organizer_updates_trip_partially(client, ana, tid):
    before = client.get(f"/api/trips/{tid}", headers=ana).json()
    r = patch(
        client,
        ana,
        tid,
        {"name": "Renamed", "budget": "999.50", "destinations": ["Lisbon", "Porto"]},
    )
    assert r.status_code == 200
    t = r.json()
    assert (
        t["name"] == "Renamed"
        and t["budget"] == "999.50"
        and t["destinations"] == ["Lisbon", "Porto"]
    )
    assert t["startsOn"] == before["startsOn"] and t["version"] == before["version"] + 1
    assert r.headers["ETag"] == f'"{t["version"]}"'
    assert client.get(f"/api/trips/{tid}", headers=ana).json() == t


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({}, "body"),
        ({"name": ""}, "name"),
        ({"budget": "-5.00"}, "budget"),
        ({"destinations": []}, "destinations"),
        ({"endsOn": "2031-02-01"}, "endsOn"),
        ({"startsOn": "2031-03-01"}, "endsOn"),
        ({"startsOn": "nope"}, "startsOn"),
    ],
)
def test_b8_invalid_updates_are_422_and_change_nothing(client, ana, tid, body, field):
    before = client.get(f"/api/trips/{tid}", headers=ana).json()
    r = patch(client, ana, tid, body)
    assert r.status_code == 422, r.text
    assert any(e["field"] == field for e in r.json()["errors"]), r.json()
    assert client.get(f"/api/trips/{tid}", headers=ana).json() == before


def test_b8_server_owned_fields_are_ignored(client, ana, tid):
    r = patch(
        client,
        ana,
        tid,
        {
            "name": "X",
            "id": "00000000-0000-0000-0000-000000000000",
            "version": 99,
            "role": "viewer",
        },
    )
    assert (
        r.status_code == 200
        and r.json()["id"] == tid
        and r.json()["version"] == 2
        and r.json()["role"] == "organizer"
    )


def test_b8_patch_requires_if_match(client, ana, tid):
    assert client.patch(f"/api/trips/{tid}", json={"name": "X"}, headers=ana).status_code == 428


# ---- B9 permissions precede conflicts ----------------------------------------------------------------------------------------------
def test_b9_non_organizers_cannot_patch_and_outsiders_learn_nothing(
    client, ana, beto, carla, dan, tid
):
    assert patch(client, beto, tid, {"name": "X"}).status_code == 403
    assert patch(client, carla, tid, {"name": "X"}).status_code == 403
    assert patch(client, dan, tid, {"name": "X"}, v=1).status_code == 404


def test_b9_stale_version_never_discloses_content_to_viewers_or_outsiders(
    client, ana, carla, dan, tid
):
    a, b = activities(client, ana, tid, 2)
    add(client, ana, tid, a, version(client, ana, tid))  # now v2; use v1 as "stale"
    viewer = add(client, carla, tid, b, 1)
    outsider = add(client, dan, tid, b, 1)
    assert viewer.status_code == 403 and outsider.status_code == 404
    for r in (viewer, outsider):
        assert "details" not in r.json() and "items" not in r.text


# ---- B10 audit -----------------------------------------------------------------------------------------------------------------------------------
def test_b10_every_successful_mutation_has_exactly_one_consecutive_audit_row(client, ana, tid, db):
    a, _ = activities(client, ana, tid, 2)
    patch(client, ana, tid, {"name": "Renamed"})
    item = add(client, ana, tid, a, version(client, ana, tid)).json()["item"]["id"]
    client.delete(
        f"/api/trips/{tid}/itinerary/items/{item}", headers=match(ana, version(client, ana, tid))
    )
    patch(client, ana, tid, {"name": "Stale"}, v=1)  # conflict: must not add a row
    rows = db.execute(
        text("SELECT version, action FROM trip_changes WHERE trip_id=:t ORDER BY version"),
        {"t": tid},
    ).all()
    assert rows == [(2, "trip.updated"), (3, "itinerary.item_added"), (4, "itinerary.item_removed")]


def test_login_helper_still_works(client):
    assert login(client, "ana")
