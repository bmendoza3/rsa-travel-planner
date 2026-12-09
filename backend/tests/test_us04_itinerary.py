"""US-04 — itinerary. B-ids map to docs/sdd/specs/US-04-itinerary.md."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import EMAILS, FakeClock, make_trip
from travel.main import create_app


def itinerary(client, headers, tid):
    return client.get(f"/api/trips/{tid}/itinerary", headers=headers)


def version(client, headers, tid):
    return itinerary(client, headers, tid).json()["tripVersion"]


def with_match(headers, v):
    return {**headers, "If-Match": f'"{v}"'}


def offers(client, headers, tid, **q):
    body = {"category": "accommodation", "travelers": 2, **q}
    r = client.post(f"/api/trips/{tid}/search", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["offers"]


def add_item(client, headers, tid, offer_id, v=None, **extra):
    v = version(client, headers, tid) if v is None else v
    return client.post(
        f"/api/trips/{tid}/itinerary/items",
        json={"offerId": offer_id, **extra},
        headers=with_match(headers, v),
    )


def pick(client, headers, tid, provider, **q):
    return next(o for o in offers(client, headers, tid, **q) if o["providerId"] == provider)


@pytest.fixture
def trip(client, ana):
    return make_trip(client, ana, destinations=["Lisbon"])


@pytest.fixture
def tid(trip):
    return trip["id"]


@pytest.fixture
def stay(client, ana, tid):
    return pick(client, ana, tid, "urban-stays")


# ---- B1 add ---------------------------------------------------------------------------
def test_b1_add_item_snapshots_the_provider_quote(client, ana, tid, stay):
    r = add_item(client, ana, tid, stay["id"])
    assert r.status_code == 201, r.text
    data = r.json()
    item = data["item"]
    assert data["tripVersion"] == 2 and r.headers["ETag"] == '"2"'
    assert item["position"] == 1 and item["offerId"] == stay["id"]
    assert item["price"] == stay["price"] and item["offerRevision"] == stay["revision"]
    assert item["validUntil"] == stay["validUntil"] and item["costKind"] == "estimate"
    for k in (
        "title",
        "startsAt",
        "endsAt",
        "travelers",
        "restrictions",
        "available",
        "providerId",
    ):
        assert k in item
    got = itinerary(client, ana, tid)
    assert got.headers["ETag"] == '"2"' and [i["id"] for i in got.json()["items"]] == [item["id"]]


def test_b1_items_are_appended_in_order(client, ana, tid):
    a = pick(client, ana, tid, "urban-stays")
    b = pick(
        client,
        ana,
        tid,
        "skyline-air",
        category="transport",
        origin="Madrid",
        startsOn="2031-02-10",
        endsOn="2031-02-10",
    )
    add_item(client, ana, tid, a["id"])
    add_item(client, ana, tid, b["id"])
    positions = [(i["position"], i["offerId"]) for i in itinerary(client, ana, tid).json()["items"]]
    assert positions == [(1, a["id"]), (2, b["id"])]


# ---- B2 price integrity --------------------------------------------------------------------------
def test_b2_client_supplied_terms_are_ignored(client, ana, tid, stay):
    r = add_item(
        client,
        ana,
        tid,
        stay["id"],
        price={"amount": "1.00", "currency": "USD"},
        title="hacked",
        startsAt="2000-01-01T00:00:00+00:00",
    )
    item = r.json()["item"]
    assert item["price"] == stay["price"] and item["title"] == stay["title"]
    assert item["startsAt"] == stay["startsAt"]


# ---- B3 bad offers (nothing saved) ----------------------------------------------------------------------
def assert_untouched(client, headers, tid):
    data = itinerary(client, headers, tid).json()
    assert data["items"] == [] and data["tripVersion"] == 1


def test_b3_unknown_offer_is_422(client, ana, tid):
    r = add_item(client, ana, tid, "urban-stays.accommodation.atlantis.2031-02-10.2031-02-12.t2")
    assert r.status_code == 422 and r.json()["code"] == "OFFER_NOT_FOUND"
    assert_untouched(client, ana, tid)


def test_b3_unavailable_offer_is_409(client, ana, tid, stay, mock_provider):
    mock_provider.set_offer(stay["id"], available=False)
    r = add_item(client, ana, tid, stay["id"])
    assert r.status_code == 409 and r.json()["code"] == "OFFER_UNAVAILABLE"
    assert_untouched(client, ana, tid)


@pytest.mark.parametrize("bad", ["../admin", "a/b", "x?y=1", "x#y", "a" * 129, "", "has space"])
def test_b3_hostile_ids_never_reach_the_provider(
    settings, db, ana_for, trip_for, fake_provider, bad
):
    fake = fake_provider(200, {})
    app = create_app(settings.model_copy(update={"provider_base_url": fake.url}))
    with TestClient(app) as c:
        headers = ana_for(c)
        tid = trip_for(c, headers)
        r = add_item(c, headers, tid, bad)
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_ERROR"
    assert fake.requests == []


def test_b3_provider_failure_is_503_and_saves_nothing(settings, db, client, ana, tid, stay):
    broken = create_app(settings.model_copy(update={"provider_base_url": "http://127.0.0.1:1/v1"}))
    with TestClient(broken) as c:
        r = add_item(c, ana, tid, stay["id"], v=1)
    assert r.status_code == 503 and r.json()["code"] == "PROVIDER_UNAVAILABLE"
    assert_untouched(client, ana, tid)


# ---- B4 duplicates ---------------------------------------------------------------------------------------------
def test_b4_duplicate_offer_is_409(client, ana, tid, stay):
    assert add_item(client, ana, tid, stay["id"]).status_code == 201
    r = add_item(client, ana, tid, stay["id"])
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_IN_ITINERARY"
    assert version(client, ana, tid) == 2


# ---- B5 remove -----------------------------------------------------------------------------------------------------
def three_items(client, ana, tid):
    ids = []
    stay = pick(client, ana, tid, "urban-stays")
    fly = pick(
        client,
        ana,
        tid,
        "skyline-air",
        category="transport",
        origin="Madrid",
        startsOn="2031-02-10",
        endsOn="2031-02-10",
    )
    tour = pick(
        client,
        ana,
        tid,
        "localtours",
        category="activity",
        startsOn="2031-02-11",
        endsOn="2031-02-11",
        travelers=2,
    )
    for o in (stay, fly, tour):
        ids.append(add_item(client, ana, tid, o["id"]).json()["item"]["id"])
    return ids


def test_b5_remove_keeps_positions_contiguous_and_bumps_version(client, ana, tid):
    first, middle, last = three_items(client, ana, tid)
    v = version(client, ana, tid)
    r = client.delete(f"/api/trips/{tid}/itinerary/items/{middle}", headers=with_match(ana, v))
    assert r.status_code == 200 and r.json()["tripVersion"] == v + 1
    items = itinerary(client, ana, tid).json()["items"]
    assert [(i["id"], i["position"]) for i in items] == [(first, 1), (last, 2)]


def test_b5_item_of_another_trip_is_404(client, ana, tid):
    other = make_trip(client, ana, destinations=["Lisbon"])["id"]
    (item_id, *_) = three_items(client, ana, tid)
    r = client.delete(
        f"/api/trips/{other}/itinerary/items/{item_id}",
        headers=with_match(ana, version(client, ana, other)),
    )
    assert r.status_code == 404
    assert len(itinerary(client, ana, tid).json()["items"]) == 3


# ---- B6 reorder ---------------------------------------------------------------------------------------------------------
def put_order(client, headers, tid, ids, v=None):
    v = version(client, headers, tid) if v is None else v
    return client.put(
        f"/api/trips/{tid}/itinerary/order", json={"itemIds": ids}, headers=with_match(headers, v)
    )


def test_b6_reorder_persists(client, ana, tid):
    ids = three_items(client, ana, tid)
    r = put_order(client, ana, tid, list(reversed(ids)))
    assert r.status_code == 200
    items = itinerary(client, ana, tid).json()["items"]
    assert [i["id"] for i in items] == list(reversed(ids)) and [i["position"] for i in items] == [
        1,
        2,
        3,
    ]


@pytest.mark.parametrize("shape", ["missing", "extra", "duplicate", "empty", "foreign"])
def test_b6_order_must_be_an_exact_permutation(client, ana, tid, shape):
    a, b, c = three_items(client, ana, tid)
    ids = {
        "missing": [a, b],
        "extra": [a, b, c, a],
        "duplicate": [a, a, b],
        "empty": [],
        "foreign": [a, b, "00000000-0000-0000-0000-000000000000"],
    }[shape]
    v = version(client, ana, tid)
    assert put_order(client, ana, tid, ids).status_code == 422
    assert version(client, ana, tid) == v


# ---- B7 persistence -----------------------------------------------------------------------------------------------------------
def test_b7_itinerary_survives_restart(settings, db, ana_for, trip_for):
    with TestClient(create_app(settings)) as first:
        headers = ana_for(first)
        tid = trip_for(first, headers)
        three_items(first, headers, tid)
        before = itinerary(first, headers, tid).json()
    with TestClient(create_app(settings)) as second:
        assert itinerary(second, headers, tid).json() == before


# ---- B8 permissions --------------------------------------------------------------------------------------------------------------------
def share(client, ana, tid):
    for who, role in (("beto", "editor"), ("carla", "viewer")):
        client.post(
            f"/api/trips/{tid}/members", json={"email": EMAILS[who], "role": role}, headers=ana
        )


@pytest.mark.parametrize(
    ("role", "expected_add"),
    [("organizer", 201), ("editor", 201), ("viewer", 403), ("outsider", 404)],
)
def test_b8_capability_matrix_for_itinerary(
    client, ana, beto, carla, dan, tid, stay, role, expected_add
):
    share(client, ana, tid)
    actor = {"organizer": ana, "editor": beto, "viewer": carla, "outsider": dan}[role]
    assert add_item(client, actor, tid, stay["id"], v=1).status_code == expected_add
    expected_read = 404 if role == "outsider" else 200
    assert itinerary(client, actor, tid).status_code == expected_read


def test_b8_viewer_cannot_remove_or_reorder(client, ana, carla, tid):
    share(client, ana, tid)
    (first, *_) = three_items(client, ana, tid)
    v = version(client, ana, tid)
    assert (
        client.delete(
            f"/api/trips/{tid}/itinerary/items/{first}", headers=with_match(carla, v)
        ).status_code
        == 403
    )
    assert put_order(client, carla, tid, [first], v=v).status_code == 403
    assert version(client, ana, tid) == v


# ---- B9 precondition -------------------------------------------------------------------------------------------------------------------------
def test_b9_missing_if_match_is_428_and_malformed_is_400(client, ana, tid, stay):
    url = f"/api/trips/{tid}/itinerary/items"
    assert client.post(url, json={"offerId": stay["id"]}, headers=ana).status_code == 428
    for bad in ("abc", '"abc"', 'W/"1"', "*", '"0"', '"-1"'):
        r = client.post(url, json={"offerId": stay["id"]}, headers={**ana, "If-Match": bad})
        assert r.status_code == 400, bad
    assert_untouched(client, ana, tid)


# ---- B10 issues / B11 notes -----------------------------------------------------------------------------------------------------------------------
def issue_codes(client, headers, tid):
    return {i["code"] for i in itinerary(client, headers, tid).json()["issues"]}


def test_b10_empty_itinerary_reports_missing_information(client, ana, tid):
    assert {"MISSING_TRANSPORT", "MISSING_ACCOMMODATION"} <= issue_codes(client, ana, tid)


def test_b10_complete_non_overlapping_plan_has_no_issues(client, ana, tid):
    stay = pick(client, ana, tid, "urban-stays")
    fly = pick(
        client,
        ana,
        tid,
        "skyline-air",
        category="transport",
        origin="Madrid",
        startsOn="2031-02-10",
        endsOn="2031-02-10",
    )
    add_item(client, ana, tid, stay["id"])
    add_item(client, ana, tid, fly["id"])
    assert itinerary(client, ana, tid).json()["issues"] == []


def test_b10_overlapping_activities_are_flagged_with_their_ids(client, ana, tid):
    day = {"category": "activity", "startsOn": "2031-02-10", "endsOn": "2031-02-10", "travelers": 2}
    a = pick(client, ana, tid, "localtours", **day)
    b = pick(client, ana, tid, "adventura", **day)
    ids = {add_item(client, ana, tid, o["id"]).json()["item"]["id"] for o in (a, b)}
    issue = next(
        i for i in itinerary(client, ana, tid).json()["issues"] if i["code"] == "SCHEDULE_OVERLAP"
    )
    assert set(issue["itemIds"]) == ids and issue["severity"] == "warning" and issue["message"]


def test_b10_overlapping_accommodations_and_outside_dates(client, ana, tid):
    for provider in ("urban-stays", "staywell"):
        add_item(client, ana, tid, pick(client, ana, tid, provider)["id"])
    late = pick(
        client,
        ana,
        tid,
        "skyline-air",
        category="transport",
        origin="Madrid",
        startsOn="2031-02-22",
        endsOn="2031-02-22",
    )
    late_id = add_item(client, ana, tid, late["id"]).json()["item"]["id"]
    issues = {i["code"]: i for i in itinerary(client, ana, tid).json()["issues"]}
    assert "ACCOMMODATION_OVERLAP" in issues
    assert issues["OUTSIDE_TRIP_DATES"]["itemIds"] == [late_id]


def test_b10_expired_prices_are_flagged_using_the_application_clock(
    settings, db, client, ana, tid, stay
):
    item_id = add_item(client, ana, tid, stay["id"]).json()["item"]["id"]
    assert "EXPIRED_PRICE" not in issue_codes(client, ana, tid)
    clock = FakeClock(datetime(2031, 1, 1, 14, 0, tzinfo=UTC))  # quote was valid until 13:00
    with TestClient(create_app(settings, clock=clock)) as later:
        issue = next(
            i for i in itinerary(later, ana, tid).json()["issues"] if i["code"] == "EXPIRED_PRICE"
        )
    assert issue["itemIds"] == [item_id]


def test_b11_simplified_rules_are_explained(client, ana, tid):
    notes = " ".join(itinerary(client, ana, tid).json()["notes"]).lower()
    for phrase in ("travel time", "utc", "quote"):
        assert phrase in notes


# ---- B12 audit trail ------------------------------------------------------------------------------------------------------------------------------------
def test_b12_each_mutation_appends_one_change_row(client, ana, tid, db):
    a, b, _ = three_items(client, ana, tid)
    client.delete(
        f"/api/trips/{tid}/itinerary/items/{a}", headers=with_match(ana, version(client, ana, tid))
    )
    put_order(
        client,
        ana,
        tid,
        [b] + [i["id"] for i in itinerary(client, ana, tid).json()["items"] if i["id"] != b],
    )
    rows = db.execute(
        text("SELECT version, action FROM trip_changes WHERE trip_id = :t ORDER BY version"),
        {"t": tid},
    ).all()
    assert [r[0] for r in rows] == [2, 3, 4, 5, 6]
    assert [r[1] for r in rows] == ["itinerary.item_added"] * 3 + [
        "itinerary.item_removed",
        "itinerary.reordered",
    ]
