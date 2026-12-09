"""US-07c — review current terms before booking (spec US-07c)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import EMAILS, make_trip
from travel.main import create_app


def match(h, v):
    return {**h, "If-Match": f'"{v}"'}


def version(client, h, tid):
    return client.get(f"/api/trips/{tid}/itinerary", headers=h).json()["tripVersion"]


def search(client, h, tid, **q):
    body = {"category": "accommodation", "travelers": 2, **q}
    return client.post(f"/api/trips/{tid}/search", json=body, headers=h).json()["offers"]


def add(client, h, tid, offer_id):
    r = client.post(
        f"/api/trips/{tid}/itinerary/items",
        json={"offerId": offer_id},
        headers=match(h, version(client, h, tid)),
    )
    assert r.status_code == 201, r.text
    return r.json()["item"]


@pytest.fixture
def tid(client, ana, beto, carla):
    tid = make_trip(client, ana, destinations=["Lisbon"])["id"]
    for who, role in (("beto", "editor"), ("carla", "viewer")):
        client.post(
            f"/api/trips/{tid}/members", json={"email": EMAILS[who], "role": role}, headers=ana
        )
    return tid


@pytest.fixture
def stay(client, ana, tid):
    offer = next(o for o in search(client, ana, tid) if o["providerId"] == "urban-stays")
    return add(client, ana, tid, offer["id"])


def review(client, h, tid):
    return client.get(f"/api/trips/{tid}/booking-review", headers=h)


def entry(client, h, tid, item_id):
    return next(e for e in review(client, h, tid).json()["items"] if e["itemId"] == item_id)


def test_b1_b3_unchanged_item_is_ready_with_current_terms(client, ana, tid, stay):
    r = review(client, ana, tid)
    assert r.status_code == 200
    e = entry(client, ana, tid, stay["id"])
    assert e["status"] == "ready"
    assert e["current"]["offerRevision"] == stay["offerRevision"]
    assert e["current"]["price"] == stay["price"] and e["current"]["validUntil"]
    assert e["saved"]["price"] == stay["price"]


def test_b2_price_change_shows_both_prices_and_delta(client, ana, tid, stay, mock_provider):
    mock_provider.set_offer(stay["offerId"], price="999.00")
    e = entry(client, ana, tid, stay["id"])
    assert e["status"] == "price_changed"
    assert e["saved"]["price"]["amount"] == stay["price"]["amount"]
    assert e["current"]["price"] == {"amount": "999.00", "currency": "USD"}
    assert e["delta"] == f"{999 - float(stay['price']['amount']):.2f}"
    assert e["current"]["offerRevision"] != stay["offerRevision"]


def test_b2_unavailable_is_reported_and_never_ready(client, ana, tid, stay, mock_provider):
    mock_provider.set_offer(stay["offerId"], available=False)
    assert entry(client, ana, tid, stay["id"])["status"] == "unavailable"


def test_b2_unknown_offer_is_not_found(client, ana, tid, stay, db):
    db.execute(
        text(
            "UPDATE itinerary_items SET offer_id = 'urban-stays.accommodation.atlantis.2031-02-10.2031-02-12.t2' WHERE id = :i"
        ),
        {"i": stay["id"]},
    )
    db.commit()
    assert entry(client, ana, tid, stay["id"])["status"] == "not_found"


def test_b7_provider_failure_is_check_failed_for_that_item_only(
    settings, db, client, ana, tid, stay
):
    broken = create_app(settings.model_copy(update={"provider_base_url": "http://127.0.0.1:1/v1"}))
    with TestClient(broken) as c:
        r = review(c, ana, tid)
    assert r.status_code == 200
    e = next(e for e in r.json()["items"] if e["itemId"] == stay["id"])
    assert e["status"] == "check_failed" and e["reason"] == "PROVIDER_UNAVAILABLE"


def test_b5_review_changes_nothing(client, ana, tid, stay, db):
    v = version(client, ana, tid)
    review(client, ana, tid)
    assert version(client, ana, tid) == v
    assert db.execute(text("SELECT count(*) FROM bookings")).scalar() == 0


def test_b6_permissions(client, ana, beto, carla, dan, tid, stay):
    assert review(client, ana, tid).status_code == 200
    assert review(client, beto, tid).status_code == 200
    assert review(client, carla, tid).status_code == 403
    assert review(client, dan, tid).status_code == 404


def test_b4_booked_items_are_listed_separately_not_reviewed(client, ana, tid, stay):
    e = entry(client, ana, tid, stay["id"])
    r = client.post(
        f"/api/trips/{tid}/checkout",
        json={
            "items": [
                {
                    "itemId": stay["id"],
                    "expectedOfferRevision": e["current"]["offerRevision"],
                    "expectedPrice": e["current"]["price"],
                }
            ]
        },
        headers=ana,
    )
    assert r.status_code == 200, r.text
    data = review(client, ana, tid).json()
    assert [i["itemId"] for i in data["items"]] == []
    assert [b["itemId"] for b in data["alreadyBooked"]] == [stay["id"]]
    assert data["alreadyBooked"][0]["status"] == "confirmed"
