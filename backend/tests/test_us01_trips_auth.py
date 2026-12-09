"""US-01 — trips and authentication. B-ids map to docs/sdd/specs/US-01-trips-and-auth.md."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from conftest import PASSWORD, forged_tokens, login, make_trip, trip_body
from travel.config import Settings
from travel.main import create_app


# ---- B1 / B2 login
def test_b1_login_returns_bearer_token(client):
    r = client.post("/api/auth/login", json={"email": "ana@example.com", "password": PASSWORD})
    assert r.status_code == 200
    data = r.json()
    assert data["tokenType"] == "bearer" and data["accessToken"] and data["expiresIn"] == 3600


def test_b2_login_failures_are_indistinguishable(client):
    wrong_pw = client.post("/api/auth/login", json={"email": "ana@example.com", "password": "nope"})
    unknown = client.post(
        "/api/auth/login", json={"email": "ghost@example.com", "password": "nope"}
    )
    assert wrong_pw.status_code == unknown.status_code == 401
    a, b = wrong_pw.json(), unknown.json()
    assert a["code"] == b["code"] == "UNAUTHORIZED" and a["message"] == b["message"]


# ---- B3 token verification
@pytest.mark.parametrize("kind", ["wrong_signature", "expired", "alg_none", "garbage"])
def test_b3_bad_tokens_rejected(client, db, kind):
    from sqlalchemy import select

    from travel.models import User

    uid = db.scalar(select(User.id).where(User.email == "ana@example.com"))
    token = forged_tokens(uid)[kind]
    r = client.get("/api/trips", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer"}, {"Authorization": "Basic x"}])
def test_b3_missing_or_malformed_auth_rejected(client, headers):
    assert client.get("/api/trips", headers=headers).status_code == 401


def test_b3_token_for_deleted_user_rejected(client, ana, db):
    db.execute(text("TRUNCATE trip_members, trips, users CASCADE"))
    db.commit()
    assert client.get("/api/trips", headers=ana).status_code == 401


# ---- B4 create
def test_b4_create_trip(client, ana):
    r = client.post("/api/trips", json=trip_body(), headers=ana)
    assert r.status_code == 201
    t = r.json()
    uuid.UUID(t["id"])
    assert t["version"] == 1 and t["role"] == "organizer"
    assert t["name"] == "Iberia 2031" and t["destinations"] == ["Lisbon", "Barcelona"]
    assert t["startsOn"] == "2031-02-10" and t["endsOn"] == "2031-02-20"


# ---- B5 validation
INVALID = {
    "name_empty": ({"name": ""}, "name"),
    "name_too_long": ({"name": "x" * 121}, "name"),
    "name_missing": ({"name": None}, "name"),
    "destinations_empty": ({"destinations": []}, "destinations"),
    "destination_blank": ({"destinations": ["Lisbon", "  "]}, "destinations"),
    "destinations_over_10": ({"destinations": [f"City{i}" for i in range(11)]}, "destinations"),
    "dates_reversed": ({"startsOn": "2031-03-01", "endsOn": "2031-02-01"}, "endsOn"),
    "date_bad_format": ({"startsOn": "10/02/2031"}, "startsOn"),
    "budget_negative": ({"budget": "-1.00"}, "budget"),
    "budget_not_string": ({"budget": 100.5}, "budget"),
    "budget_three_decimals": ({"budget": "10.123"}, "budget"),
    "budget_not_numeric": ({"budget": "lots"}, "budget"),
    "budget_too_large": ({"budget": "10000000000.00"}, "budget"),
}


@pytest.mark.parametrize("case", INVALID)
def test_b5_invalid_input_gives_actionable_feedback_and_saves_nothing(client, ana, db, case):
    patch, field = INVALID[case]
    body = trip_body()
    for k, v in patch.items():
        if v is None:
            body.pop(k)
        else:
            body[k] = v
    r = client.post("/api/trips", json=body, headers=ana)
    assert r.status_code == 422, r.text
    err = r.json()
    assert err["code"] == "VALIDATION_ERROR" and err["requestId"]
    assert any(e["field"] == field and e["message"] for e in err["errors"]), err
    assert db.execute(text("SELECT count(*) FROM trips")).scalar() == 0


# ---- B6 / B7 return and list
def test_b6_member_can_return_to_trip_in_another_session(client, ana):
    created = make_trip(client, ana)
    again = login(client, "ana")  # a brand-new session/token
    r = client.get(f"/api/trips/{created['id']}", headers=again)
    assert r.status_code == 200
    assert r.json() == created


def test_b7_list_returns_only_own_trips_newest_first(client, ana, dan):
    first = make_trip(client, ana, name="First")
    second = make_trip(client, ana, name="Second")
    make_trip(client, dan, name="Dan's")
    names = [t["name"] for t in client.get("/api/trips", headers=ana).json()]
    assert names == ["Second", "First"]
    assert {t["id"] for t in client.get("/api/trips", headers=ana).json()} == {
        first["id"],
        second["id"],
    }


# ---- B8 restart
def test_b8_trip_survives_application_restart(settings: Settings, db: Session):
    with TestClient(create_app(settings)) as first:
        headers = login(first, "ana")
        created = make_trip(first, headers)
    with TestClient(create_app(settings)) as second:  # fresh app, fresh engine
        r = second.get(f"/api/trips/{created['id']}", headers=headers)
        assert r.status_code == 200 and r.json() == created


# ---- B9 isolation
def test_b9_non_member_gets_404_identical_to_missing(client, ana, dan):
    created = make_trip(client, ana)
    real = client.get(f"/api/trips/{created['id']}", headers=dan)
    missing = client.get(f"/api/trips/{uuid.uuid4()}", headers=dan)
    assert real.status_code == missing.status_code == 404
    assert real.json()["code"] == missing.json()["code"] == "NOT_FOUND"
    assert real.json()["message"] == missing.json()["message"]


def test_b9_malformed_trip_id_is_404_not_500(client, ana):
    assert client.get("/api/trips/not-a-uuid", headers=ana).status_code == 404


# ---- B10 mass assignment
def test_b10_server_owned_fields_are_ignored(client, ana):
    forged_id = str(uuid.uuid4())
    body = trip_body(id=forged_id, version=99, createdBy=forged_id, role="viewer")
    t = client.post("/api/trips", json=body, headers=ana).json()
    assert t["id"] != forged_id and t["version"] == 1 and t["role"] == "organizer"


# ---- B11 money exactness
@pytest.mark.parametrize("amount", ["0.00", "1234.50", "9999999999.99", "7"])
def test_b11_budget_round_trips_exactly(client, ana, amount):
    t = make_trip(client, ana, budget=amount)
    expected = amount if "." in amount else f"{amount}.00"
    assert t["budget"] == expected
    assert client.get(f"/api/trips/{t['id']}", headers=ana).json()["budget"] == expected


def test_error_responses_do_not_leak_internals(client, ana):
    r = client.post(
        "/api/trips", content=b"{broken", headers={**ana, "Content-Type": "application/json"}
    )
    assert r.status_code in (400, 422)
    assert "Traceback" not in r.text and "sqlalchemy" not in r.text.lower()
