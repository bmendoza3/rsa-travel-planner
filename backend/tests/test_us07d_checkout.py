"""US-07d — explicit checkout with definitive outcomes (spec US-07d)."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from conftest import EMAILS, make_trip


def match(h, v):
    return {**h, "If-Match": f'"{v}"'}


def version(client, h, tid):
    return client.get(f"/api/trips/{tid}/itinerary", headers=h).json()["tripVersion"]


def offers(client, h, tid, **q):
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
    return add(
        client,
        ana,
        tid,
        next(o for o in offers(client, ana, tid) if o["providerId"] == "urban-stays")["id"],
    )


@pytest.fixture
def tour(client, ana, tid):
    o = next(
        o
        for o in offers(
            client, ana, tid, category="activity", startsOn="2031-02-11", endsOn="2031-02-11"
        )
        if o["providerId"] == "localtours"
    )
    return add(client, ana, tid, o["id"])


def terms(item, **over):
    t = {
        "itemId": item["id"],
        "expectedOfferRevision": item["offerRevision"],
        "expectedPrice": item["price"],
    }
    t.update(over)
    return t


def checkout(client, h, tid, *items):
    return client.post(f"/api/trips/{tid}/checkout", json={"items": list(items)}, headers=h)


def result(r, item):
    return next(x for x in r.json()["results"] if x["itemId"] == item["id"])


def rows(db, tid):
    return db.execute(
        text(
            "SELECT status, failure_code, attempts FROM bookings WHERE trip_id = :t ORDER BY created_at"
        ),
        {"t": tid},
    ).all()


# ---- B1 / B3 confirmed ----------------------------------------------------------------------------
def test_b1_nothing_is_booked_without_checkout(client, ana, tid, stay, db):
    client.get(f"/api/trips/{tid}/booking-review", headers=ana)
    assert rows(db, tid) == []


def test_b3_confirmed_booking_retains_accepted_offer_and_price(
    client, ana, tid, stay, mock_provider
):
    r = checkout(client, ana, tid, terms(stay))
    assert r.status_code == 200, r.text
    x = result(r, stay)
    assert x["outcome"] == "confirmed" and x["booking"]["status"] == "confirmed"
    b = x["booking"]
    assert b["acceptedPrice"] == stay["price"] and b["acceptedOffer"]["id"] == stay["offerId"]
    assert b["acceptedOffer"]["revision"] == stay["offerRevision"]
    assert "idempotencyKey" not in b and "clientReference" not in b
    got = client.get(f"/api/trips/{tid}/bookings/{b['id']}", headers=ana)
    assert got.status_code == 200 and got.json()["status"] == "confirmed"
    assert [
        x["id"] for x in client.get(f"/api/trips/{tid}/bookings", headers=ana).json()["bookings"]
    ] == [b["id"]]


# ---- B2 intent persisted first and sent unchanged -----------------------------------------------------------
def test_b2_provider_receives_the_persisted_reference_and_key(
    client, ana, tid, stay, db, settings, fake_provider
):
    from fastapi.testclient import TestClient

    from travel.main import create_app

    fake = fake_provider(503, {"code": "X", "message": "x"})
    app = create_app(
        settings.model_copy(
            update={"provider_base_url": fake.url, "booking_retry_backoff_seconds": 0.0}
        )
    )
    with TestClient(app) as c:
        checkout(c, ana, tid, terms(stay))
    posts = [r for r in fake.requests if r["method"] == "POST"]
    assert len({r["idempotency_key"] for r in posts}) == 1  # retries reuse the intent
    post = posts[0]
    ref, key = db.execute(
        text("SELECT client_reference, idempotency_key FROM bookings WHERE trip_id = :t"),
        {"t": tid},
    ).one()
    assert post["body"]["clientReference"] == ref and post["idempotency_key"] == key
    assert post["body"]["expectedOfferRevision"] == stay["offerRevision"]
    assert (
        post["body"]["expectedPrice"] == stay["price"]
        and post["body"]["offerId"] == stay["offerId"]
    )


# ---- B4 pending / failed ------------------------------------------------------------------------------------------
def test_b4_pending_stays_pending(client, ana, tid, stay, mock_provider):
    mock_provider.booking_mode(outcome="pending")
    x = result(checkout(client, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "pending" and x["booking"]["status"] == "pending"


def test_b4_provider_failure_is_failed_with_the_provider_reason(
    client, ana, tid, stay, mock_provider
):
    mock_provider.booking_mode(outcome="failed")
    x = result(checkout(client, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "failed" and x["booking"]["status"] == "failed"
    assert x["booking"]["failure"]["code"] == "SUPPLIER_REJECTED" and x["nextSteps"]


# ---- B5 changed terms ---------------------------------------------------------------------------------------------------
def test_b5_changed_terms_require_confirmation_and_book_nothing(
    client, ana, tid, stay, mock_provider
):
    mock_provider.set_offer(stay["offerId"], price="777.00")
    x = result(checkout(client, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "terms_changed"
    assert x["currentTerms"]["price"] == {"amount": "777.00", "currency": "USD"}
    assert x["booking"]["status"] == "failed" and x["booking"]["failure"]["code"] == "OFFER_CHANGED"
    assert mock_provider.booking_by_reference(_ref(client, tid)) is None


def _ref(client, tid):
    from sqlalchemy import create_engine

    from conftest import TEST_DB_URL

    with create_engine(TEST_DB_URL).connect() as c:
        return c.execute(
            text("SELECT client_reference FROM bookings WHERE trip_id = :t"), {"t": tid}
        ).scalar()


def test_b5_user_confirms_new_terms_and_rebooks_with_a_new_intent(
    client, ana, tid, stay, mock_provider, db
):
    mock_provider.set_offer(stay["offerId"], price="777.00")
    x = result(checkout(client, ana, tid, terms(stay)), stay)
    cur = x["currentTerms"]
    again = result(
        checkout(
            client,
            ana,
            tid,
            terms(stay, expectedOfferRevision=cur["offerRevision"], expectedPrice=cur["price"]),
        ),
        stay,
    )
    assert (
        again["outcome"] == "confirmed" and again["booking"]["acceptedPrice"]["amount"] == "777.00"
    )
    assert [r[0] for r in rows(db, tid)] == ["failed", "confirmed"]
    refs = {r[0] for r in db.execute(text("SELECT client_reference FROM bookings")).all()}
    assert len(refs) == 2


# ---- B6 / B7 definitive rejections ------------------------------------------------------------------------------------------
def test_b6_unavailable_is_never_booked(client, ana, tid, stay, mock_provider):
    mock_provider.set_offer(stay["offerId"], available=False)
    x = result(checkout(client, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "unavailable" and x["booking"]["failure"]["code"] == "OFFER_UNAVAILABLE"
    assert "confirmed" not in str(x["booking"]["status"])


def test_b7_rate_limited_is_failed_not_unknown(client, ana, tid, stay, mock_provider):
    mock_provider.booking_mode(behavior="rate_limited")
    x = result(checkout(client, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "failed" and x["booking"]["failure"]["code"] == "RATE_LIMITED"


# ---- B8 indefinite outcomes ---------------------------------------------------------------------------------------------------
def test_b8_unreachable_provider_is_unknown_never_success_or_failure(
    settings, db, client, ana, tid, stay
):
    from fastapi.testclient import TestClient

    from travel.main import create_app

    app = create_app(settings.model_copy(update={"provider_base_url": "http://127.0.0.1:1/v1"}))
    with TestClient(app) as c:
        x = result(checkout(c, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "unknown" and x["booking"]["status"] == "unknown"
    assert any("do not" in s.lower() for s in x["nextSteps"])


def test_b8_lost_response_is_unknown_even_though_the_provider_booked(
    settings, db, client, ana, tid, stay, mock_provider
):
    from fastapi.testclient import TestClient

    from travel.main import create_app

    mock_provider.booking_mode(behavior="lose_response", delayMs=900)
    app = create_app(
        settings.model_copy(update={"provider_timeout_seconds": 0.3, "booking_max_attempts": 1})
    )
    with TestClient(app) as c:
        x = result(checkout(c, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "unknown"
    ref = db.execute(
        text("SELECT client_reference FROM bookings WHERE trip_id = :t"), {"t": tid}
    ).scalar()
    import time

    time.sleep(1.0)
    assert mock_provider.booking_by_reference(ref)["status"] == "confirmed"


# ---- B9 partial outcomes -------------------------------------------------------------------------------------------------------------
def test_b9_each_item_has_its_own_outcome_and_confirmed_ones_remain(
    client, ana, tid, stay, tour, mock_provider
):
    mock_provider.booking_mode(outcome="failed", providerId="localtours")
    r = checkout(client, ana, tid, terms(stay), terms(tour))
    assert r.status_code == 200
    assert result(r, stay)["outcome"] == "confirmed" and result(r, tour)["outcome"] == "failed"
    assert result(r, tour)["nextSteps"]
    s = r.json()["summary"]
    assert s == {
        "confirmed": 1,
        "failed": 1,
        "pending": 0,
        "unknown": 0,
        "unavailable": 0,
        "terms_changed": 0,
        "already_active": 0,
    }
    listed = {
        b["itemId"]: b["status"]
        for b in client.get(f"/api/trips/{tid}/bookings", headers=ana).json()["bookings"]
    }
    assert listed == {stay["id"]: "confirmed", tour["id"]: "failed"}


# ---- B10 no double booking ----------------------------------------------------------------------------------------------------------------
def test_b10_second_checkout_does_not_call_the_provider_again(client, ana, tid, stay, db):
    checkout(client, ana, tid, terms(stay))
    x = result(checkout(client, ana, tid, terms(stay)), stay)
    assert x["outcome"] == "already_active"
    assert len(rows(db, tid)) == 1


def test_b10_concurrent_checkouts_book_once(client, ana, tid, stay, db, mock_provider):
    barrier = threading.Barrier(6)

    def go(_):
        barrier.wait()
        return checkout(client, ana, tid, terms(stay))

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(go, range(6)))
    outcomes = sorted(result(r, stay)["outcome"] for r in results)
    assert outcomes == ["already_active"] * 5 + ["confirmed"]
    assert len(rows(db, tid)) == 1


# ---- B11 reads / B12 guard ------------------------------------------------------------------------------------------------------------------
def test_b11_bookings_are_scoped_to_their_trip(client, ana, tid, stay):
    b = result(checkout(client, ana, tid, terms(stay)), stay)["booking"]
    other = make_trip(client, ana, destinations=["Lisbon"])["id"]
    assert client.get(f"/api/trips/{other}/bookings/{b['id']}", headers=ana).status_code == 404
    assert client.get(f"/api/trips/{tid}/bookings/{uuid.uuid4()}", headers=ana).status_code == 404
    assert client.get(f"/api/trips/{tid}/bookings/not-a-uuid", headers=ana).status_code == 404


def test_b12_confirmed_item_cannot_be_removed_but_failed_can(
    client, ana, tid, stay, tour, mock_provider
):
    mock_provider.booking_mode(outcome="failed", providerId="localtours")
    checkout(client, ana, tid, terms(stay), terms(tour))
    url = "/api/trips/{}/itinerary/items/{}"
    r = client.delete(url.format(tid, stay["id"]), headers=match(ana, version(client, ana, tid)))
    assert r.status_code == 409 and r.json()["code"] == "ITEM_HAS_BOOKING"
    r = client.delete(url.format(tid, tour["id"]), headers=match(ana, version(client, ana, tid)))
    assert r.status_code == 200


# ---- B13 validation -----------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad",
    [
        {"items": []},
        {"items": [{"itemId": "x"}]},
        {
            "items": [
                {
                    "itemId": "not-a-uuid",
                    "expectedOfferRevision": "r",
                    "expectedPrice": {"amount": "1.00", "currency": "USD"},
                }
            ]
        },
        {"items": "nope"},
    ],
)
def test_b13_malformed_requests_are_422_with_no_provider_calls(client, ana, tid, stay, db, bad):
    assert client.post(f"/api/trips/{tid}/checkout", json=bad, headers=ana).status_code == 422
    assert rows(db, tid) == []


@pytest.mark.parametrize(
    "price",
    [
        {"amount": "12.5", "currency": "USD"},
        {"amount": "1.00", "currency": "EUR"},
        {"amount": "-1.00", "currency": "USD"},
    ],
)
def test_b13_bad_money_is_422(client, ana, tid, stay, price):
    assert checkout(client, ana, tid, terms(stay, expectedPrice=price)).status_code == 422


def test_b13_item_of_another_trip_is_404_and_duplicates_are_422(client, ana, tid, stay):
    other = make_trip(client, ana, destinations=["Lisbon"])["id"]
    assert checkout(client, ana, other, terms(stay)).status_code == 404
    assert checkout(client, ana, tid, terms(stay), terms(stay)).status_code == 422


def test_b13_too_many_items_is_422(client, ana, tid, stay):
    assert (
        checkout(
            client, ana, tid, *[terms(stay, itemId=str(uuid.uuid4())) for _ in range(21)]
        ).status_code
        == 422
    )


# ---- B14 permissions --------------------------------------------------------------------------------------------------------------------------------
def test_b14_permissions(client, ana, beto, carla, dan, tid, stay):
    assert checkout(client, carla, tid, terms(stay)).status_code == 403
    assert checkout(client, dan, tid, terms(stay)).status_code == 404
    assert client.get(f"/api/trips/{tid}/bookings", headers=carla).status_code == 200
    assert client.get(f"/api/trips/{tid}/bookings", headers=dan).status_code == 404
    assert checkout(client, beto, tid, terms(stay)).status_code == 200


# ---- B15 audit ---------------------------------------------------------------------------------------------------------------------------------------------
def test_b15_checkout_is_recorded(client, ana, tid, stay, tour, db):
    checkout(client, ana, tid, terms(stay), terms(tour))
    (n, user) = db.execute(
        text("SELECT item_count, user_id FROM checkouts WHERE trip_id = :t"), {"t": tid}
    ).one()
    assert n == 2 and user
