"""US-07a — offer lookup, quote refresh, scenario controls (see spec US-07a)."""

from datetime import UTC, datetime, timedelta

import pytest

from conftest import AUTH, NOW, make_client, search

ACCOM = {
    "category": "accommodation",
    "destination": "Lisbon",
    "startsOn": "2031-02-10",
    "endsOn": "2031-02-12",
    "travelers": 2,
    "providerId": "urban-stays",
}
TRANSPORT = {
    "category": "transport",
    "origin": "Madrid",
    "destination": "Lisbon",
    "startsOn": "2031-02-10",
    "endsOn": "2031-02-10",
    "travelers": 2,
    "providerId": "skyline-air",
}
ACTIVITY = {
    "category": "activity",
    "destination": "Lisbon",
    "startsOn": "2031-02-10",
    "endsOn": "2031-02-12",
    "travelers": 3,
    "providerId": "localtours",
}


def first_offer(client, body):
    return search(client, body).json()["offers"][0]


def get_offer(client, offer_id, headers=AUTH):
    return client.get(f"/v1/offers/{offer_id}", headers=headers)


def override(client, offer_id, **body):
    r = client.put(f"/_control/offers/{offer_id}", json=body, headers=AUTH)
    assert r.status_code == 204, r.text


# ---- B1 / B2
def test_b1_requires_bearer(client):
    offer = first_offer(client, ACCOM)
    assert get_offer(client, offer["id"], headers={}).status_code == 401
    assert (
        get_offer(client, offer["id"], headers={"Authorization": "Bearer nope"}).status_code == 401
    )


@pytest.mark.parametrize(
    "offer_id",
    [
        "x",
        "nope.transport.madrid.lisbon.2031-02-10.t2",
        "skyline-air.transport.madrid.lisbon.bad-date.t2",
        "skyline-air.transport.madrid.lisbon.2031-02-10.t999",
        "..%2F..%2Fetc%2Fpasswd",
        "a" * 500,
        "skyline-air.accommodation.lisbon.2031-02-10.2031-02-12.t2",
    ],
)
def test_b2_unknown_or_hostile_ids_are_404(client, offer_id):
    r = get_offer(client, offer_id)
    assert r.status_code == 404
    assert r.json()["code"] == "NOT_FOUND" and r.json()["requestId"]


# ---- B3 same offer as search
@pytest.mark.parametrize(
    "body", [ACCOM, TRANSPORT, ACTIVITY], ids=["accommodation", "transport", "activity"]
)
def test_b3_lookup_matches_search(client, body):
    offer = first_offer(client, body)
    r = get_offer(client, offer["id"])
    assert r.status_code == 200
    assert r.json() == offer


# ---- B4 revision semantics
def test_b4_revision_stable_then_changes_with_terms(client):
    offer = first_offer(client, ACCOM)
    assert get_offer(client, offer["id"]).json()["revision"] == offer["revision"]
    override(client, offer["id"], price="999.00")
    changed = get_offer(client, offer["id"]).json()
    assert changed["price"]["amount"] == "999.00" and changed["revision"] != offer["revision"]
    override(client, offer["id"], price=offer["price"]["amount"])
    assert get_offer(client, offer["id"]).json()["revision"] == offer["revision"]


def test_b4_different_party_is_a_different_offer(client):
    a = first_offer(client, ACCOM)
    b = first_offer(client, {**ACCOM, "travelers": 4})
    assert a["id"] != b["id"] and a["revision"] != b["revision"]


# ---- B5 refresh
def test_b5_expired_quote_is_refreshed_with_new_revision(client):
    offer = first_offer(client, ACCOM)
    later = (NOW + timedelta(hours=2)).isoformat()
    assert client.post("/_control/clock", json={"now": later}, headers=AUTH).status_code == 204
    refreshed = get_offer(client, offer["id"]).json()
    assert datetime.fromisoformat(refreshed["validUntil"]) > NOW + timedelta(hours=2)
    assert refreshed["revision"] != offer["revision"]
    assert refreshed["available"] is True and refreshed["price"] == offer["price"]


# ---- B6 started
def test_b6_started_offer_is_unavailable_not_404(client):
    offer = first_offer(client, ACCOM)
    after_checkin = datetime(2031, 2, 10, 16, 0, tzinfo=UTC).isoformat()
    client.post("/_control/clock", json={"now": after_checkin}, headers=AUTH)
    r = get_offer(client, offer["id"])
    assert r.status_code == 200 and r.json()["available"] is False


# ---- B7 offer override affects lookup and search
def test_b7_override_is_visible_in_lookup_and_search_and_reset_clears_it(client):
    offer = first_offer(client, ACCOM)
    override(client, offer["id"], available=False, price="500.00")
    looked = get_offer(client, offer["id"]).json()
    in_search = next(o for o in search(client, ACCOM).json()["offers"] if o["id"] == offer["id"])
    assert looked == in_search
    assert looked["available"] is False and looked["price"]["amount"] == "500.00"
    assert client.post("/_control/reset", headers=AUTH).status_code == 204
    assert get_offer(client, offer["id"]).json() == offer


@pytest.mark.parametrize(
    "body", [{"price": "-1.00"}, {"price": "1.5"}, {"price": 10}, {"available": "no"}, {}]
)
def test_b7_invalid_override_is_400(client, body):
    offer = first_offer(client, ACCOM)
    r = client.put(f"/_control/offers/{offer['id']}", json=body, headers=AUTH)
    assert r.status_code == 400


def test_b7_override_of_unknown_offer_is_404(client):
    r = client.put("/_control/offers/nope", json={"available": False}, headers=AUTH)
    assert r.status_code == 404


# ---- B8 controls
def test_b8_clock_control_moves_search_clock_and_reset_restores(client):
    client.post("/_control/clock", json={"now": "2031-01-02T00:00:00+00:00"}, headers=AUTH)
    assert search(client, ACCOM).json()["searchedAt"].startswith("2031-01-02")
    client.post("/_control/reset", headers=AUTH)
    assert datetime.fromisoformat(search(client, ACCOM).json()["searchedAt"]) == NOW


def test_b8_clock_rejects_bad_input(client):
    assert (
        client.post("/_control/clock", json={"now": "yesterday"}, headers=AUTH).status_code == 400
    )
    assert (
        client.post(
            "/_control/clock", json={"now": "2031-01-02T00:00:00"}, headers=AUTH
        ).status_code
        == 400
    )


def test_b8_controls_disabled_and_authenticated():
    with make_client(control=False) as c:
        assert (
            c.post("/_control/clock", json={"now": NOW.isoformat()}, headers=AUTH).status_code
            == 404
        )
        assert (
            c.put("/_control/offers/x", json={"available": False}, headers=AUTH).status_code == 404
        )
    with make_client() as c:
        assert c.post("/_control/clock", json={"now": NOW.isoformat()}).status_code == 401
        assert c.put("/_control/offers/x", json={"available": False}).status_code == 401


# ---- B8 a quote deadline is stable until it expires (found by running the UI with the real clock)
def test_b8_validity_and_revision_are_stable_within_a_quote_window(client):
    offer = first_offer(client, ACCOM)
    later = (NOW + timedelta(minutes=10)).isoformat()
    assert client.post("/_control/clock", json={"now": later}, headers=AUTH).status_code == 204
    again = get_offer(client, offer["id"]).json()
    assert again["validUntil"] == offer["validUntil"]
    assert again["revision"] == offer["revision"]


def test_b8_quote_is_valid_for_at_least_thirty_minutes_when_issued(client):
    for minutes in (0, 7, 29, 30, 44, 59):
        t = NOW + timedelta(minutes=minutes)
        assert (
            client.post("/_control/clock", json={"now": t.isoformat()}, headers=AUTH).status_code
            == 204
        )
        offer = first_offer(client, ACCOM)
        assert datetime.fromisoformat(offer["validUntil"]) - t >= timedelta(minutes=30)
