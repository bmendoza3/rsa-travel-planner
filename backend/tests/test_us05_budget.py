"""US-05 — budget (spec US-05)."""

from decimal import Decimal

import pytest

from conftest import make_trip


def match(h, v):
    return {**h, "If-Match": f'"{v}"'}


def version(client, h, tid):
    return client.get(f"/api/trips/{tid}/itinerary", headers=h).json()["tripVersion"]


def add_offer(client, h, tid, provider, **q):
    body = {"category": "accommodation", "travelers": 2, **q}
    offer = next(
        o
        for o in client.post(f"/api/trips/{tid}/search", json=body, headers=h).json()["offers"]
        if o["providerId"] == provider
    )
    r = client.post(
        f"/api/trips/{tid}/itinerary/items",
        json={"offerId": offer["id"]},
        headers=match(h, version(client, h, tid)),
    )
    assert r.status_code == 201, r.text
    return r.json()["item"]


def book(client, h, tid, item):
    t = {
        "itemId": item["id"],
        "expectedOfferRevision": item["offerRevision"],
        "expectedPrice": item["price"],
    }
    return client.post(f"/api/trips/{tid}/checkout", json={"items": [t]}, headers=h).json()[
        "results"
    ][0]


def budget(client, h, tid):
    r = client.get(f"/api/trips/{tid}/budget", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def tid(client, ana):
    return make_trip(client, ana, destinations=["Lisbon"], budget="1000.00")["id"]


def line(b, item):
    return next(x for x in b["lines"] if x["itemId"] == item["id"])


def d(x):
    return Decimal(x["amount"])


def test_b1_b3_b4_empty_trip(client, ana, tid):
    b = budget(client, ana, tid)
    assert b["lines"] == [] and b["total"] == {"amount": "0.00", "currency": "USD"}
    assert (
        b["remaining"]["amount"] == "1000.00"
        and b["status"] == "within"
        and b["usedPercent"] == "0.0"
    )


def test_b1_b2_b3_estimates_sum_exactly(client, ana, tid):
    stay = add_offer(client, ana, tid, "urban-stays")
    tour = add_offer(
        client,
        ana,
        tid,
        "localtours",
        category="activity",
        startsOn="2031-02-11",
        endsOn="2031-02-11",
    )
    b = budget(client, ana, tid)
    assert {x["kind"] for x in b["lines"]} == {"estimate"}
    assert d(line(b, stay)["amount"]) == d(stay["price"])
    assert d(b["estimatedTotal"]) == d(stay["price"]) + d(tour["price"]) == d(b["total"])
    assert b["confirmedTotal"]["amount"] == "0.00"
    assert d(b["remaining"]) == Decimal("1000.00") - d(b["total"])


def test_b2_confirmed_uses_accepted_price_and_separates_totals(client, ana, tid):
    stay = add_offer(client, ana, tid, "urban-stays")
    tour = add_offer(
        client,
        ana,
        tid,
        "localtours",
        category="activity",
        startsOn="2031-02-11",
        endsOn="2031-02-11",
    )
    assert book(client, ana, tid, stay)["outcome"] == "confirmed"
    b = budget(client, ana, tid)
    assert line(b, stay)["kind"] == "confirmed" and line(b, tour)["kind"] == "estimate"
    assert d(b["confirmedTotal"]) == d(stay["price"]) and d(b["estimatedTotal"]) == d(tour["price"])
    assert d(b["total"]) == d(b["confirmedTotal"]) + d(b["estimatedTotal"])


@pytest.mark.parametrize("outcome", ["pending", "failed"])
def test_b2_only_confirmed_counts_as_confirmed(client, ana, tid, mock_provider, outcome):
    stay = add_offer(client, ana, tid, "urban-stays")
    mock_provider.booking_mode(outcome=outcome)
    book(client, ana, tid, stay)
    x = line(budget(client, ana, tid), stay)
    assert x["kind"] == "estimate" and x["bookingStatus"] == outcome


def test_b2_unknown_is_flagged_not_confirmed(settings, db, client, ana, tid):
    from fastapi.testclient import TestClient

    from travel.main import create_app

    stay = add_offer(client, ana, tid, "urban-stays")
    app = create_app(settings.model_copy(update={"provider_base_url": "http://127.0.0.1:1/v1"}))
    with TestClient(app) as c:
        book(c, ana, tid, stay)
    x = line(budget(client, ana, tid), stay)
    assert x["kind"] == "estimate" and x["bookingStatus"] == "unknown"


def test_b5_confirmed_line_is_stable_when_the_provider_price_changes(
    client, ana, tid, mock_provider
):
    stay = add_offer(client, ana, tid, "urban-stays")
    book(client, ana, tid, stay)
    before = budget(client, ana, tid)
    mock_provider.set_offer(stay["offerId"], price="9999.00")
    after = budget(client, ana, tid)
    assert after == before
    assert line(after, stay)["amount"] == stay["price"]


def test_b5_quote_differing_from_accepted_price_is_visible(client, ana, tid, mock_provider):
    stay = add_offer(client, ana, tid, "urban-stays")
    mock_provider.set_offer(stay["offerId"], price="500.00")
    current = client.get(f"/api/trips/{tid}/booking-review", headers=ana).json()["items"][0][
        "current"
    ]
    t = {
        "itemId": stay["id"],
        "expectedOfferRevision": current["offerRevision"],
        "expectedPrice": current["price"],
    }
    client.post(f"/api/trips/{tid}/checkout", json={"items": [t]}, headers=ana)
    x = line(budget(client, ana, tid), stay)
    assert x["kind"] == "confirmed" and x["amount"]["amount"] == "500.00"
    assert x["quotedAmount"] == stay["price"]


def test_b4_over_budget(client, ana):
    tid = make_trip(client, ana, destinations=["Lisbon"], budget="10.00")["id"]
    add_offer(client, ana, tid, "urban-stays")
    b = budget(client, ana, tid)
    assert b["status"] == "over" and d(b["remaining"]) < 0


def test_b6_percent_rounds_half_up_to_one_decimal(client, ana):
    tid = make_trip(client, ana, destinations=["Lisbon"], budget="3.00")["id"]
    add_offer(client, ana, tid, "urban-stays")
    pct = budget(client, ana, tid)["usedPercent"]
    assert pct.count(".") == 1 and len(pct.split(".")[1]) == 1
    assert Decimal(pct) == (d(budget(client, ana, tid)["total"]) / Decimal("3.00") * 100).quantize(
        Decimal("0.1"), rounding="ROUND_HALF_UP"
    )


def test_b6_b7_notes_state_rounding_and_per_option_pricing(client, ana, tid):
    notes = " ".join(budget(client, ana, tid)["notes"]).lower()
    for phrase in ("usd", "half-up", "whole option", "not per-person"):
        assert phrase in notes


def test_b8_permissions(client, ana, beto, carla, dan, tid):
    client.post(
        f"/api/trips/{tid}/members",
        json={"email": "carla@example.com", "role": "viewer"},
        headers=ana,
    )
    assert client.get(f"/api/trips/{tid}/budget", headers=carla).status_code == 200
    assert client.get(f"/api/trips/{tid}/budget", headers=dan).status_code == 404
