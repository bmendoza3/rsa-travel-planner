"""US-07b — provider mock bookings (see spec US-07b)."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from conftest import AUTH, NOW, make_client, search

OTHER = {"Authorization": "Bearer travel-demo-token-other"}
ACCOM = {
    "category": "accommodation",
    "destination": "Lisbon",
    "startsOn": "2031-02-10",
    "endsOn": "2031-02-12",
    "travelers": 2,
}


def offer_of(client, provider="urban-stays", **q):
    body = {**ACCOM, "providerId": provider, **q}
    return search(client, body).json()["offers"][0]


def req_body(offer, ref="ref-1", **over):
    body = {
        "clientReference": ref,
        "offerId": offer["id"],
        "expectedOfferRevision": offer["revision"],
        "expectedPrice": offer["price"],
    }
    body.update(over)
    return body


def book(client, offer, ref="ref-1", key="key-1", headers=AUTH, **over):
    h = {**headers, "Idempotency-Key": key} if key is not None else dict(headers)
    return client.post("/v1/bookings", json=req_body(offer, ref, **over), headers=h)


def control(client, path, **body):
    r = client.put(f"/_control/{path}", json=body, headers=AUTH)
    assert r.status_code == 204, r.text


def resolve(client, outcome, **extra):
    return client.post(
        "/_control/bookings/resolve", json={"outcome": outcome, **extra}, headers=AUTH
    )


def by_ref(client, ref, headers=AUTH):
    return client.get(f"/v1/bookings/by-reference/{ref}", headers=headers)


# ---- B1 / B2 --------------------------------------------------------------------------
def test_b1_requires_bearer(client):
    offer = offer_of(client)
    assert book(client, offer, headers={}).status_code == 401
    assert client.get("/v1/bookings/x", headers={}).status_code == 401
    assert client.get("/v1/bookings/by-reference/x", headers={}).status_code == 401


@pytest.mark.parametrize(
    "case",
    [
        "no_key",
        "empty_key",
        "long_key",
        "missing_field",
        "extra_field",
        "bad_price",
        "long_ref",
        "empty_ref",
        "null_field",
    ],
)
def test_b2_invalid_requests_are_400_and_create_nothing(client, case):
    offer = offer_of(client)
    key, body = "key-1", req_body(offer)
    if case == "no_key":
        key = None
    elif case == "empty_key":
        key = ""
    elif case == "long_key":
        key = "k" * 129
    elif case == "missing_field":
        del body["expectedPrice"]
    elif case == "extra_field":
        body["surprise"] = 1
    elif case == "bad_price":
        body["expectedPrice"] = {"amount": "12.5", "currency": "USD"}
    elif case == "long_ref":
        body["clientReference"] = "r" * 129
    elif case == "empty_ref":
        body["clientReference"] = ""
    elif case == "null_field":
        body["clientReference"] = None
    headers = dict(AUTH) if key is None else {**AUTH, "Idempotency-Key": key}
    r = client.post("/v1/bookings", json=body, headers=headers)
    assert r.status_code == 400 and r.json()["code"] == "BAD_REQUEST"
    assert by_ref(client, "ref-1").status_code == 404


def test_b2_non_json_body_is_400(client):
    r = client.post(
        "/v1/bookings",
        content=b"{no",
        headers={**AUTH, "Idempotency-Key": "k", "Content-Type": "application/json"},
    )
    assert r.status_code == 400


# ---- B3 accept ------------------------------------------------------------------------------------
def test_b3_accepts_and_returns_the_same_record_by_id_and_reference(client):
    offer = offer_of(client)
    r = book(client, offer)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "confirmed" and b["clientReference"] == "ref-1" and "failure" not in b
    assert b["offer"] == offer and b["createdAt"] == b["updatedAt"] == NOW.isoformat()
    assert client.get(f"/v1/bookings/{b['id']}", headers=AUTH).json() == b
    assert by_ref(client, "ref-1").json() == b


# ---- B4 / B5 / B6 -------------------------------------------------------------------------------------
def test_b4_unknown_offer_is_404_and_creates_nothing(client):
    offer = offer_of(client)
    r = book(client, {**offer, "id": "urban-stays.accommodation.atlantis.2031-02-10.2031-02-12.t2"})
    assert r.status_code == 404
    assert by_ref(client, "ref-1").status_code == 404


@pytest.mark.parametrize(
    "what", ["revision", "price", "price_changed_after_review", "quote_expired"]
)
def test_b5_changed_terms_are_409_offer_changed(client, what):
    offer = offer_of(client)
    over = {}
    if what == "revision":
        over = {"expectedOfferRevision": "r-stale"}
    elif what == "price":
        over = {"expectedPrice": {"amount": "1.00", "currency": "USD"}}
    elif what == "price_changed_after_review":
        client.put(f"/_control/offers/{offer['id']}", json={"price": "999.00"}, headers=AUTH)
    else:
        client.post(
            "/_control/clock", json={"now": (NOW + timedelta(hours=2)).isoformat()}, headers=AUTH
        )
    r = book(client, offer, **over)
    assert r.status_code == 409 and r.json()["code"] == "OFFER_CHANGED"
    assert by_ref(client, "ref-1").status_code == 404


def test_b6_unavailable_is_409_offer_unavailable_even_though_revision_also_changed(client):
    offer = offer_of(client)
    client.put(f"/_control/offers/{offer['id']}", json={"available": False}, headers=AUTH)
    r = book(client, offer)
    assert r.status_code == 409 and r.json()["code"] == "OFFER_UNAVAILABLE"
    assert by_ref(client, "ref-1").status_code == 404


# ---- B7 idempotency ------------------------------------------------------------------------------------------
def test_b7_replay_returns_200_with_the_same_booking(client):
    offer = offer_of(client)
    first = book(client, offer).json()
    again = book(client, offer)
    assert again.status_code == 200 and again.json() == first


def test_b7_json_key_order_does_not_matter(client):
    offer = offer_of(client)
    first = book(client, offer).json()
    body = req_body(offer)
    reordered = json.dumps(dict(reversed(list(body.items()))))
    r = client.post(
        "/v1/bookings",
        content=reordered,
        headers={**AUTH, "Idempotency-Key": "key-1", "Content-Type": "application/json"},
    )
    assert r.status_code == 200 and r.json()["id"] == first["id"]


def test_b7_replay_ignores_later_quote_changes_and_expiry(client):
    offer = offer_of(client)
    first = book(client, offer).json()
    client.put(
        f"/_control/offers/{offer['id']}", json={"price": "5.00", "available": False}, headers=AUTH
    )
    client.post(
        "/_control/clock", json={"now": (NOW + timedelta(days=1)).isoformat()}, headers=AUTH
    )
    again = book(client, offer)
    assert again.status_code == 200 and again.json() == first


def test_b7_same_key_different_body_is_idempotency_conflict(client):
    offer = offer_of(client)
    book(client, offer)
    r = book(client, offer, ref="another-ref")
    assert r.status_code == 409 and r.json()["code"] == "IDEMPOTENCY_CONFLICT"
    assert by_ref(client, "another-ref").status_code == 404


def test_b7_concurrent_identical_requests_create_exactly_one_booking(client):
    offer = offer_of(client)
    barrier = threading.Barrier(8)

    def call(_):
        barrier.wait()
        return book(client, offer)

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(call, range(8)))
    assert sorted(r.status_code for r in results) == [200] * 7 + [201]
    assert len({r.json()["id"] for r in results}) == 1


# ---- B8 reference uniqueness ------------------------------------------------------------------------------------------
def test_b8_new_key_with_used_reference_is_reference_conflict(client):
    offer = offer_of(client)
    first = book(client, offer).json()
    r = book(client, offer, key="key-2")
    assert r.status_code == 409 and r.json()["code"] == "REFERENCE_CONFLICT"
    assert by_ref(client, "ref-1").json()["id"] == first["id"]


# ---- B9 caller scoping --------------------------------------------------------------------------------------------------
def test_b9_bookings_are_private_to_the_caller_and_keys_are_scoped(client):
    offer = offer_of(client)
    mine = book(client, offer).json()
    assert client.get(f"/v1/bookings/{mine['id']}", headers=OTHER).status_code == 404
    assert by_ref(client, "ref-1", headers=OTHER).status_code == 404
    theirs = book(client, offer, headers=OTHER)
    assert theirs.status_code == 201 and theirs.json()["id"] != mine["id"]


# ---- B10 lookups ------------------------------------------------------------------------------------------------------------
def test_b10_unknown_lookups_are_404_and_pending_is_visible(client):
    assert client.get("/v1/bookings/nope", headers=AUTH).status_code == 404
    assert by_ref(client, "nope").status_code == 404
    control(client, "bookings", outcome="pending")
    offer = offer_of(client)
    created = book(client, offer)
    assert created.status_code == 201 and created.json()["status"] == "pending"
    assert by_ref(client, "ref-1").json()["status"] == "pending"


# ---- B11 durability -------------------------------------------------------------------------------------------------------------
def test_b11_bookings_survive_restart(tmp_path):
    db = str(tmp_path / "bookings.sqlite3")
    with make_client(db_path=db) as first:
        offer = offer_of(first)
        created = book(first, offer).json()
    with make_client(db_path=db) as second:
        assert by_ref(second, "ref-1").json() == created
        assert book(second, offer).status_code == 200  # idempotency record survived
        assert book(second, offer, key="other").status_code == 409  # reference survived


# ---- B12 transitions --------------------------------------------------------------------------------------------------------------
def test_b12_pending_resolves_and_only_status_and_updated_at_change(client):
    control(client, "bookings", outcome="pending")
    offer = offer_of(client)
    pending = book(client, offer).json()
    later = (NOW + timedelta(minutes=5)).isoformat()
    client.post("/_control/clock", json={"now": later}, headers=AUTH)
    assert resolve(client, "confirmed").status_code == 204
    done = by_ref(client, "ref-1").json()
    assert done["status"] == "confirmed" and done["updatedAt"] == later
    assert done["createdAt"] == pending["createdAt"] and done["offer"] == pending["offer"]
    assert done["id"] == pending["id"]


def test_b12_terminal_states_do_not_reverse(client):
    control(client, "bookings", outcome="pending")
    offer = offer_of(client)
    created = book(client, offer).json()
    assert (
        resolve(
            client,
            "failed",
            bookingId=created["id"],
            failure={"code": "SUPPLIER_REJECTED", "message": "No rooms."},
        ).status_code
        == 204
    )
    failed = by_ref(client, "ref-1").json()
    assert failed["status"] == "failed" and failed["failure"] == {
        "code": "SUPPLIER_REJECTED",
        "message": "No rooms.",
    }
    assert resolve(client, "confirmed", bookingId=created["id"]).status_code == 409
    assert by_ref(client, "ref-1").json()["status"] == "failed"
    replay = book(client, offer)
    assert replay.status_code == 200 and replay.json()["status"] == "failed"


def test_b12_failed_immediately_is_a_201_with_failure(client):
    control(client, "bookings", outcome="failed")
    r = book(client, offer_of(client))
    assert r.status_code == 201 and r.json()["status"] == "failed" and r.json()["failure"]["code"]


# ---- B13 partial scenario -----------------------------------------------------------------------------------------------------------
def test_b13_outcome_can_be_set_per_supplier(client):
    control(client, "bookings", outcome="failed", providerId="staywell")
    stay = offer_of(client, "staywell")
    other = offer_of(client, "urban-stays")
    assert book(client, stay, ref="a", key="ka").json()["status"] == "failed"
    assert book(client, other, ref="b", key="kb").json()["status"] == "confirmed"


# ---- B14 lost response ----------------------------------------------------------------------------------------------------------------
def test_b14_lose_response_still_persists_the_booking(client):
    control(client, "bookings", behavior="lose_response", delayMs=150)
    offer = offer_of(client)
    import time

    t0 = time.monotonic()
    r = book(client, offer)
    assert time.monotonic() - t0 >= 0.15 and r.status_code == 201
    assert by_ref(client, "ref-1").json()["id"] == r.json()["id"]


# ---- B15 outages ------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("behavior", "status"), [("unavailable", 503), ("rate_limited", 429)])
def test_b15_create_outages_create_nothing(client, behavior, status):
    offer = offer_of(client)
    control(client, "bookings", behavior=behavior)
    assert book(client, offer).status_code == status
    control(client, "bookings", behavior="ok")
    assert by_ref(client, "ref-1").status_code == 404


@pytest.mark.parametrize(("behavior", "status"), [("unavailable", 503), ("rate_limited", 429)])
def test_b15_read_outages_affect_lookups_only(client, behavior, status):
    offer = offer_of(client)
    created = book(client, offer).json()
    control(client, "reads", behavior=behavior)
    assert by_ref(client, "ref-1").status_code == status
    assert client.get(f"/v1/bookings/{created['id']}", headers=AUTH).status_code == status
    control(client, "reads", behavior="ok")
    assert by_ref(client, "ref-1").status_code == 200


# ---- B16 reset ------------------------------------------------------------------------------------------------------------------------------
def test_b16_reset_clears_bookings_and_scenarios(client):
    offer = offer_of(client)
    book(client, offer)
    control(client, "bookings", behavior="unavailable")
    assert client.post("/_control/reset", headers=AUTH).status_code == 204
    assert by_ref(client, "ref-1").status_code == 404
    assert book(client, offer).status_code == 201


def test_control_bookings_rejects_bad_input(client):
    for body in (
        {"behavior": "explode"},
        {"outcome": "maybe"},
        {"delayMs": -1},
        {"providerId": "nope", "outcome": "failed"},
        {},
    ):
        assert client.put("/_control/bookings", json=body, headers=AUTH).status_code == 400, body
    assert (
        client.put("/_control/reads", json={"behavior": "lose_response"}, headers=AUTH).status_code
        == 400
    )
    assert resolve(client, "confirmed", bookingId="nope").status_code == 404


def test_b9_booking_with_a_quote_seen_minutes_ago_is_accepted(client):
    """Real clocks move between review and checkout; the quote must not 'change' by itself."""
    offer = offer_of(client)
    later = (NOW + timedelta(minutes=10)).isoformat()
    assert client.post("/_control/clock", json={"now": later}, headers=AUTH).status_code == 204
    r = book(client, offer)
    assert r.status_code == 201, r.text
