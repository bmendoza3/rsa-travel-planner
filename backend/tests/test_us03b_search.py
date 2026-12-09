"""US-03b — backend search. B-ids map to docs/sdd/specs/US-03b-backend-search.md."""

import time

import pytest
from fastapi.testclient import TestClient

from conftest import make_trip
from travel.main import create_app

ACCOM = {"category": "accommodation", "travelers": 2}


def search(client, headers, trip_id, **body):
    return client.post(f"/api/trips/{trip_id}/search", json=body, headers=headers)


@pytest.fixture
def trip(client, ana):
    return make_trip(client, ana, destinations=["Lisbon"])


# ---- B1 complete
def test_b1_complete_search_shows_required_information(client, ana, trip):
    r = search(client, ana, trip["id"], **ACCOM)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "complete" and data["warnings"] == []
    assert data["offers"] and data["searchedAt"] and data["retrievedAt"]
    o = data["offers"][0]
    for key in ("providerId", "title", "startsAt", "endsAt", "available", "restrictions"):
        assert key in o
    assert o["price"]["currency"] == "USD" and o["price"]["amount"].count(".") == 1
    assert {x["providerId"] for x in data["offers"]} == {"staywell", "urban-stays"}


# ---- B2 access
def test_b2_every_member_role_can_search_and_outsiders_cannot(client, ana, beto, carla, dan, trip):
    for who, email in (("beto", "beto@example.com"), ("carla", "carla@example.com")):
        role = "editor" if who == "beto" else "viewer"
        client.post(
            f"/api/trips/{trip['id']}/members", json={"email": email, "role": role}, headers=ana
        )
    for headers in (ana, beto, carla):
        assert search(client, headers, trip["id"], **ACCOM).status_code == 200
    assert search(client, dan, trip["id"], **ACCOM).status_code == 404
    assert client.post(f"/api/trips/{trip['id']}/search", json=ACCOM).status_code == 401


# ---- B3 defaults
def test_b3_defaults_come_from_the_trip_and_can_be_overridden(client, ana, trip):
    default = search(client, ana, trip["id"], **ACCOM).json()
    assert all(o["destination"] == "Lisbon" for o in default["offers"])
    other = search(client, ana, trip["id"], destination="Barcelona", **ACCOM).json()
    assert other["offers"] and all(o["destination"] == "Barcelona" for o in other["offers"])
    narrow = search(
        client, ana, trip["id"], startsOn="2031-02-10", endsOn="2031-02-11", **ACCOM
    ).json()
    assert all(o["endsAt"].startswith("2031-02-11") for o in narrow["offers"])


# ---- B4 validation (provider not called)
@pytest.mark.parametrize(
    "patch",
    [
        {"travelers": 0},
        {"travelers": 21},
        {"travelers": "2"},
        {"category": "flights"},
        {"category": "transport"},
        {"startsOn": "2031-03-01", "endsOn": "2031-02-01"},
        {"startsOn": "nope"},
    ],
)
def test_b4_invalid_search_is_422_and_provider_not_called(client, ana, trip, fake_provider, patch):
    fake = fake_provider(200, {})
    app = create_app(client.app.state.settings.model_copy(update={"provider_base_url": fake.url}))
    with TestClient(app) as c:
        r = c.post(f"/api/trips/{trip['id']}/search", json={**ACCOM, **patch}, headers=ana)
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_ERROR"
    assert fake.requests == []


# ---- B5 partial / B6 empty / B7 failed
def test_b5_partial_keeps_healthy_offers_and_names_failed_supplier(
    client, ana, trip, mock_provider
):
    mock_provider.set_mode("staywell", "timeout")
    data = search(client, ana, trip["id"], **ACCOM).json()
    assert data["status"] == "partial"
    assert [(w["providerId"], w["code"]) for w in data["warnings"]] == [
        ("staywell", "PROVIDER_TIMEOUT")
    ]
    assert {o["providerId"] for o in data["offers"]} == {"urban-stays"}


def test_b6_empty_is_distinct_from_failure(client, ana, trip):
    data = search(client, ana, trip["id"], destination="Atlantis", **ACCOM).json()
    assert data["status"] == "empty" and data["offers"] == [] and data["warnings"] == []


def test_b7_all_suppliers_failing_is_503_search_failed(client, ana, trip, mock_provider):
    mock_provider.set_mode("staywell", "unavailable")
    mock_provider.set_mode("urban-stays", "unavailable")
    r = search(client, ana, trip["id"], **ACCOM)
    assert r.status_code == 503
    body = r.json()
    assert body["code"] == "SEARCH_FAILED" and body["details"]["reason"] == "PROVIDER_UNAVAILABLE"


def test_b7_single_rate_limited_supplier_is_429(client, ana, trip, mock_provider):
    mock_provider.set_mode("staywell", "rate_limited")
    r = search(client, ana, trip["id"], providerId="staywell", **ACCOM)
    assert r.status_code == 429 and r.json()["code"] == "RATE_LIMITED"


# ---- B8 bounded waiting
def test_b8_slow_provider_times_out_instead_of_waiting(
    settings, db, ana_for, trip_for, mock_provider
):
    mock_provider.set_mode("staywell", "slow", delay_ms=1500)
    mock_provider.set_mode("urban-stays", "slow", delay_ms=1500)
    app = create_app(settings.model_copy(update={"provider_timeout_seconds": 0.3}))
    with TestClient(app) as c:
        headers = ana_for(c)
        tid = trip_for(c, headers)
        started = time.monotonic()
        r = c.post(f"/api/trips/{tid}/search", json=ACCOM, headers=headers)
        elapsed = time.monotonic() - started
    assert r.status_code == 503 and r.json()["details"]["reason"] == "PROVIDER_TIMEOUT"
    assert elapsed < 1.2


def test_b8_unreachable_provider_is_503(settings, db, ana_for, trip_for):
    app = create_app(settings.model_copy(update={"provider_base_url": "http://127.0.0.1:1/v1"}))
    with TestClient(app) as c:
        headers = ana_for(c)
        tid = trip_for(c, headers)
        r = c.post(f"/api/trips/{tid}/search", json=ACCOM, headers=headers)
    assert r.status_code == 503 and r.json()["details"]["reason"] == "PROVIDER_UNAVAILABLE"


# ---- B9 quotes are not bookings / B10 freshness
def test_b9_offers_are_quotes_not_guarantees(client, ana, trip):
    data = search(client, ana, trip["id"], **ACCOM).json()
    assert data["notice"] and "not" in data["notice"].lower()
    assert all(o["priceType"] == "quote" and o["guaranteed"] is False for o in data["offers"])
    assert not any("bookingId" in o or o.get("status") == "confirmed" for o in data["offers"])


def test_b10_freshness_is_explicit(client, ana, trip):
    data = search(client, ana, trip["id"], **ACCOM).json()
    assert data["searchedAt"].startswith("2031-01-01T12:00:00")
    assert all(o["validUntil"] for o in data["offers"])
    assert data["freshness"]["expiresAt"] == min(o["validUntil"] for o in data["offers"])
    empty = search(client, ana, trip["id"], destination="Atlantis", **ACCOM).json()
    assert empty["freshness"]["expiresAt"] is None


# ---- B11 untrusted provider data
@pytest.mark.parametrize(
    "body",
    [
        {"unexpected": True},
        {"offers": "nope", "partial": False, "warnings": [], "searchedAt": "x"},
        {
            "offers": [{"id": "x"}],
            "partial": False,
            "warnings": [],
            "searchedAt": "2031-01-01T12:00:00Z",
        },
        [1, 2, 3],
    ],
)
def test_b11_malformed_provider_response_is_503(
    settings, db, ana_for, trip_for, fake_provider, body
):
    fake = fake_provider(200, body)
    app = create_app(settings.model_copy(update={"provider_base_url": fake.url}))
    with TestClient(app) as c:
        headers = ana_for(c)
        tid = trip_for(c, headers)
        r = c.post(f"/api/trips/{tid}/search", json=ACCOM, headers=headers)
    assert r.status_code == 503 and r.json()["details"]["reason"] == "PROVIDER_BAD_RESPONSE"


# ---- B12 provider auth failure
def test_b12_bad_provider_token_is_503_without_leaking_secrets(settings, db, ana_for, trip_for):
    app = create_app(settings.model_copy(update={"provider_token": "wrong"}))
    with TestClient(app) as c:
        headers = ana_for(c)
        tid = trip_for(c, headers)
        r = c.post(f"/api/trips/{tid}/search", json=ACCOM, headers=headers)
    assert r.status_code == 503 and r.json()["details"]["reason"] == "PROVIDER_AUTH"
    assert "wrong" not in r.text and "travel-demo-token" not in r.text


# ---- B13 data minimization
def test_b13_provider_request_carries_no_user_or_trip_identifiers(
    settings, db, ana_for, trip_for, fake_provider
):
    ok = {"offers": [], "partial": False, "warnings": [], "searchedAt": "2031-01-01T12:00:00+00:00"}
    fake = fake_provider(200, ok)
    app = create_app(settings.model_copy(update={"provider_base_url": fake.url}))
    with TestClient(app) as c:
        headers = ana_for(c)
        tid = trip_for(c, headers)
        c.post(f"/api/trips/{tid}/search", json=ACCOM, headers=headers)
    (req,) = fake.requests
    assert set(req["body"]) <= {
        "category",
        "destination",
        "origin",
        "startsOn",
        "endsOn",
        "travelers",
        "providerId",
    }
    assert tid not in str(req["body"]) and "ana" not in str(req["body"]).lower()
    assert req["auth"] == "Bearer travel-demo-token"
