"""US-03a — provider mock search. Test ids map to behaviors B1..B12 in the spec."""

import re
import time
from datetime import UTC, date, datetime

import pytest

from conftest import AUTH, NOW, make_client, search, set_mode

ACCOM = {"staywell", "urban-stays"}
TRANSPORT = {"skyline-air", "rail-iberia"}
ACTIVITY = {"localtours", "adventura"}


# ---- B1 auth ---------------------------------------------------------------
@pytest.mark.parametrize(
    "headers",
    [
        None,
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer wrong-token"},
    ],
)
def test_b1_requires_bearer(client, body, headers):
    r = search(client, body, headers=headers or {"X-Other": "1"})
    assert r.status_code == 401
    err = r.json()
    assert err["code"] == "UNAUTHORIZED" and err["requestId"] and err["message"]


# ---- B2 validation ---------------------------------------------------------
BAD = {
    "missing_destination": lambda b: b.pop("destination"),
    "dates_reversed": lambda b: b.update(startsOn="2031-02-12", endsOn="2031-02-10"),
    "travelers_zero": lambda b: b.update(travelers=0),
    "travelers_21": lambda b: b.update(travelers=21),
    "travelers_string": lambda b: b.update(travelers="2"),
    "bad_category": lambda b: b.update(category="flights"),
    "transport_without_origin": lambda b: b.update(category="transport"),
    "unknown_provider": lambda b: b.update(providerId="nope"),
    "provider_wrong_category": lambda b: b.update(providerId="skyline-air"),
    "bad_date": lambda b: b.update(startsOn="10/02/2031"),
    "oversize_destination": lambda b: b.update(destination="x" * 201),
    "empty_destination": lambda b: b.update(destination=""),
    "provider_null": lambda b: b.update(providerId=None),
    "origin_null": lambda b: b.update(origin=None),
    "window_over_90_days": lambda b: b.update(startsOn="2031-02-10", endsOn="2031-06-30"),
}


@pytest.mark.parametrize("case", BAD)
def test_b2_invalid_request_is_400(client, body, case):
    BAD[case](body)
    r = search(client, body)
    assert r.status_code == 400, r.text
    err = r.json()
    assert err["code"] == "BAD_REQUEST" and err["requestId"] and err["message"]


def test_b2_malformed_json_is_400(client):
    r = client.post(
        "/v1/offers/search",
        content=b"{not json",
        headers={**AUTH, "Content-Type": "application/json"},
    )
    assert r.status_code == 400 and r.json()["code"] == "BAD_REQUEST"


def test_b2_oversized_body_rejected(client, body):
    body["destination"] = "x" * 300_000
    r = client.post("/v1/offers/search", json=body, headers=AUTH)
    assert r.status_code == 400  # contract documents no 413


# ---- B3 case-insensitive ---------------------------------------------------
def test_b3_destination_and_origin_case_insensitive(client):
    a = {
        "category": "transport",
        "origin": "Madrid",
        "destination": "Lisbon",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-11",
        "travelers": 1,
    }
    b = {**a, "origin": "MADRID", "destination": "lisbon"}
    ra, rb = search(client, a).json(), search(client, b).json()
    assert ra["offers"], "fixture must return transport offers"
    assert ra["offers"] == rb["offers"]


# ---- B4 party and window fit -------------------------------------------------
@pytest.mark.parametrize("category", ["transport", "accommodation", "activity"])
def test_b4_offers_fit_party_and_window(client, category):
    req = {
        "category": category,
        "destination": "Lisbon",
        "origin": "Madrid",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-13",
        "travelers": 3,
    }
    offers = search(client, req).json()["offers"]
    assert offers
    lo, hi = date(2031, 2, 10), date(2031, 2, 13)
    for o in offers:
        assert o["travelers"] == 3
        assert lo <= datetime.fromisoformat(o["startsAt"]).date() <= hi
        assert lo <= datetime.fromisoformat(o["endsAt"]).date() <= hi
        assert o["category"] == category


# ---- B5 total pricing ------------------------------------------------------
def test_b5_money_format_and_totals(client):
    base = {
        "category": "transport",
        "origin": "Madrid",
        "destination": "Lisbon",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-10",
    }
    one = {
        o["id"].rsplit(".", 1)[0]: o
        for o in search(client, {**base, "travelers": 1}).json()["offers"]
    }
    two = {
        o["id"].rsplit(".", 1)[0]: o
        for o in search(client, {**base, "travelers": 2}).json()["offers"]
    }
    assert one and one.keys() == two.keys()
    for key, o1 in one.items():
        assert re.fullmatch(r"(0|[1-9][0-9]*)\.[0-9]{2}", o1["price"]["amount"])
        assert o1["price"]["currency"] == "USD"
        # fixture rule: transport total = per-seat fare x travelers (documented in spec)
        assert float(two[key]["price"]["amount"]) == pytest.approx(2 * float(o1["price"]["amount"]))


def test_b5_accommodation_rooms_rule(client, body):
    body["providerId"] = "urban-stays"
    two = search(client, {**body, "travelers": 2}).json()["offers"][0]
    four = search(client, {**body, "travelers": 4}).json()["offers"][0]
    assert float(four["price"]["amount"]) == pytest.approx(2 * float(two["price"]["amount"]))


# ---- B6 supplier selection ---------------------------------------------------
@pytest.mark.parametrize(
    ("category", "expected"),
    [("accommodation", ACCOM), ("transport", TRANSPORT), ("activity", ACTIVITY)],
)
def test_b6_all_suppliers_when_provider_omitted(client, category, expected):
    req = {
        "category": category,
        "origin": "Madrid",
        "destination": "Lisbon",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-13",
        "travelers": 2,
    }
    providers = {o["providerId"] for o in search(client, req).json()["offers"]}
    assert providers == expected


def test_b6_single_supplier_when_provider_supplied(client, body):
    body["providerId"] = "staywell"
    providers = {o["providerId"] for o in search(client, body).json()["offers"]}
    assert providers == {"staywell"}


# ---- B7 partial results ------------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("unavailable", "PROVIDER_UNAVAILABLE"),
        ("timeout", "PROVIDER_TIMEOUT"),
        ("rate_limited", "RATE_LIMITED"),
    ],
)
def test_b7_partial_when_one_supplier_fails(client, body, mode, code):
    set_mode(client, "staywell", mode)
    data = search(client, body).json()
    assert search(client, body).status_code == 200
    assert data["partial"] is True
    assert [(w["providerId"], w["code"]) for w in data["warnings"]] == [("staywell", code)]
    assert data["warnings"][0]["message"]
    assert data["offers"] and {o["providerId"] for o in data["offers"]} == {"urban-stays"}


# ---- B8 total failure --------------------------------------------------------
def test_b8_all_suppliers_failing_is_503(client, body):
    set_mode(client, "staywell", "unavailable")
    set_mode(client, "urban-stays", "timeout")
    r = search(client, body)
    assert r.status_code == 503
    assert r.json()["code"] == "PROVIDER_UNAVAILABLE" and r.json()["requestId"]


def test_b8_single_supplier_rate_limited_is_429(client, body):
    set_mode(client, "staywell", "rate_limited")
    r = search(client, {**body, "providerId": "staywell"})
    assert r.status_code == 429 and r.json()["code"] == "RATE_LIMITED"


def test_b8_single_supplier_unavailable_is_503(client, body):
    set_mode(client, "staywell", "unavailable")
    assert search(client, {**body, "providerId": "staywell"}).status_code == 503


# ---- B9 empty ---------------------------------------------------------------
@pytest.mark.parametrize(
    "patch",
    [{"destination": "Atlantis"}, {"startsOn": "2031-02-10", "endsOn": "2031-02-10"}],
    ids=["unknown_destination", "zero_nights"],
)
def test_b9_empty_result_is_200_not_partial(client, body, patch):
    data = search(client, {**body, **patch}).json()
    assert data["offers"] == [] and data["partial"] is False and data["warnings"] == []


def test_b9_transport_same_origin_and_destination_is_empty(client):
    req = {
        "category": "transport",
        "origin": "Lisbon",
        "destination": "Lisbon",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-11",
        "travelers": 1,
    }
    assert search(client, req).json()["offers"] == []


# ---- B10 offer completeness --------------------------------------------------
REQUIRED = {
    "id",
    "providerId",
    "category",
    "title",
    "description",
    "destination",
    "startsAt",
    "endsAt",
    "travelers",
    "price",
    "revision",
    "available",
    "validUntil",
}


def test_b10_offers_complete_and_some_unavailable(client):
    req = {
        "category": "accommodation",
        "destination": "Barcelona",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-12",
        "travelers": 2,
    }
    offers = search(client, req).json()["offers"]
    assert offers and all(REQUIRED <= o.keys() for o in offers)
    assert any(o["available"] is False for o in offers), "fixture must include an unavailable offer"
    assert any(o["available"] is True for o in offers)
    assert len({o["id"] for o in offers}) == len(offers)


def test_b10_transport_has_origin_and_restrictions(client):
    req = {
        "category": "transport",
        "origin": "Madrid",
        "destination": "Lisbon",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-10",
        "travelers": 1,
    }
    for o in search(client, req).json()["offers"]:
        assert o["origin"].lower() == "madrid"
        assert isinstance(o["restrictions"], list) and o["restrictions"]
        assert isinstance(o["revision"], str) and o["revision"]


# ---- B11 clock ----------------------------------------------------------------
def test_b11_searched_at_and_validity_follow_clock(client, body):
    data = search(client, body).json()
    assert datetime.fromisoformat(data["searchedAt"]) == NOW
    for o in data["offers"]:
        assert datetime.fromisoformat(o["validUntil"]) > NOW
        assert datetime.fromisoformat(o["startsAt"]) > NOW


def test_b11_window_not_in_future_returns_nothing(client, body):
    body.update(startsOn="2030-12-30", endsOn="2031-01-01")
    assert search(client, body).json()["offers"] == []


def test_b11_other_clock_shifts_validity():
    later = datetime(2031, 2, 11, 9, 0, tzinfo=UTC)
    with make_client(now=later) as c:
        body = {
            "category": "accommodation",
            "destination": "Lisbon",
            "startsOn": "2031-02-10",
            "endsOn": "2031-02-12",
            "travelers": 2,
        }
        assert search(c, body).json()["offers"] == []  # check-in already past


# ---- B12 control interface ------------------------------------------------------
def test_b12_control_disabled_by_default_is_404():
    with make_client(control=False) as c:
        r = c.put("/_control/suppliers/staywell", json={"mode": "unavailable"}, headers=AUTH)
        assert r.status_code == 404


def test_b12_control_requires_bearer(client):
    r = client.put("/_control/suppliers/staywell", json={"mode": "unavailable"})
    assert r.status_code == 401


def test_b12_control_rejects_bad_mode_or_supplier(client):
    assert (
        client.put("/_control/suppliers/staywell", json={"mode": "bogus"}, headers=AUTH).status_code
        == 400
    )
    assert (
        client.put("/_control/suppliers/nope", json={"mode": "ok"}, headers=AUTH).status_code == 400
    )


def test_b12_reset_restores_ok_and_is_deterministic(client, body):
    first = search(client, body).json()
    set_mode(client, "staywell", "unavailable")
    assert search(client, body).json()["partial"] is True
    assert client.post("/_control/reset", headers=AUTH).status_code == 204
    assert search(client, body).json() == first


def test_b12_slow_mode_delays_but_succeeds(client, body):
    set_mode(client, "staywell", "slow", delay_ms=150)
    t0 = time.monotonic()
    data = search(client, {**body, "providerId": "staywell"}).json()
    assert time.monotonic() - t0 >= 0.15
    assert data["partial"] is False and data["offers"]


def test_b1_other_demo_token_identifies_another_caller(client, body):
    r = search(client, body, headers={"Authorization": "Bearer travel-demo-token-other"})
    assert r.status_code == 200


def test_wrong_method_is_405_with_allow_header(client):
    r = client.request("DELETE", "/v1/offers/search", headers=AUTH)
    assert r.status_code == 405
    assert "POST" in r.headers["allow"]
    assert r.json()["requestId"]
