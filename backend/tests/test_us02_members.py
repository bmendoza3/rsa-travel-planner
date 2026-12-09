"""US-02 — sharing and roles. B-ids map to docs/sdd/specs/US-02-sharing-and-roles.md."""

import uuid

import pytest
from sqlalchemy import select

from conftest import EMAILS, make_trip
from travel.models import User


def uid(db, who):
    return db.scalar(select(User.id).where(User.email == EMAILS[who]))


def add(client, headers, trip_id, who, role):
    return client.post(
        f"/api/trips/{trip_id}/members", json={"email": EMAILS[who], "role": role}, headers=headers
    )


# ---- B1 add / B9 list
def test_b1_organizer_adds_editor_and_viewer(client, ana, beto, carla):
    t = make_trip(client, ana)
    r = add(client, ana, t["id"], "beto", "editor")
    assert r.status_code == 201
    m = r.json()
    assert m["email"] == EMAILS["beto"] and m["role"] == "editor" and m["displayName"]
    assert add(client, ana, t["id"], "carla", "viewer").status_code == 201
    assert client.get(f"/api/trips/{t['id']}", headers=beto).json()["role"] == "editor"
    assert client.get(f"/api/trips/{t['id']}", headers=carla).json()["role"] == "viewer"


def test_b9_members_visible_to_members_only(client, ana, beto, dan):
    t = make_trip(client, ana)
    add(client, ana, t["id"], "beto", "editor")
    rows = client.get(f"/api/trips/{t['id']}/members", headers=beto).json()
    assert {(m["email"], m["role"]) for m in rows} == {
        (EMAILS["ana"], "organizer"),
        (EMAILS["beto"], "editor"),
    }
    assert client.get(f"/api/trips/{t['id']}/members", headers=dan).status_code == 404


# ---- B2 role validation
@pytest.mark.parametrize("role", ["organizer", "admin", "", None, 3])
def test_b2_invalid_or_organizer_role_rejected(client, ana, role):
    t = make_trip(client, ana)
    r = client.post(
        f"/api/trips/{t['id']}/members", json={"email": EMAILS["beto"], "role": role}, headers=ana
    )
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_ERROR"


# ---- B3 only organizers manage
@pytest.mark.parametrize("actor", ["beto", "carla"])
def test_b3_non_organizer_members_cannot_manage(client, ana, beto, carla, actor):
    t = make_trip(client, ana)
    add(client, ana, t["id"], "beto", "editor")
    add(client, ana, t["id"], "carla", "viewer")
    headers = {"beto": beto, "carla": carla}[actor]
    tid = t["id"]
    assert add(client, headers, tid, "dan", "viewer").status_code == 403
    r = client.patch(
        f"/api/trips/{tid}/members/{uuid.uuid4()}", json={"role": "viewer"}, headers=headers
    )
    assert r.status_code == 403
    assert (
        client.delete(f"/api/trips/{tid}/members/{uuid.uuid4()}", headers=headers).status_code
        == 403
    )


def test_b3_non_member_gets_404_on_manage_endpoints(client, ana, dan, db):
    t = make_trip(client, ana)
    assert add(client, dan, t["id"], "beto", "viewer").status_code == 404
    r = client.delete(f"/api/trips/{t['id']}/members/{uid(db, 'ana')}", headers=dan)
    assert r.status_code == 404


# ---- B4 unknown user / B5 duplicate
def test_b4_unknown_user_is_404(client, ana):
    t = make_trip(client, ana)
    r = client.post(
        f"/api/trips/{t['id']}/members",
        json={"email": "ghost@example.com", "role": "viewer"},
        headers=ana,
    )
    assert r.status_code == 404 and r.json()["code"] == "USER_NOT_FOUND"


def test_b5_duplicate_member_is_409(client, ana):
    t = make_trip(client, ana)
    assert add(client, ana, t["id"], "beto", "editor").status_code == 201
    assert add(client, ana, t["id"], "beto", "viewer").status_code == 409


# ---- B6 change role (takes effect immediately)
def test_b6_role_change_applies_on_next_request(client, ana, beto, db):
    t = make_trip(client, ana)
    add(client, ana, t["id"], "beto", "editor")
    r = client.patch(
        f"/api/trips/{t['id']}/members/{uid(db, 'beto')}", json={"role": "viewer"}, headers=ana
    )
    assert r.status_code == 200 and r.json()["role"] == "viewer"
    assert client.get(f"/api/trips/{t['id']}", headers=beto).json()["role"] == "viewer"


# ---- B7 remove
def test_b7_removed_member_loses_access_immediately(client, ana, beto, db):
    t = make_trip(client, ana)
    add(client, ana, t["id"], "beto", "viewer")
    assert client.get(f"/api/trips/{t['id']}", headers=beto).status_code == 200
    assert (
        client.delete(f"/api/trips/{t['id']}/members/{uid(db, 'beto')}", headers=ana).status_code
        == 204
    )
    assert client.get(f"/api/trips/{t['id']}", headers=beto).status_code == 404
    assert client.get("/api/trips", headers=beto).json() == []


# ---- B8 organizer protected
def test_b8_organizer_cannot_be_demoted_or_removed(client, ana, db):
    t = make_trip(client, ana)
    me = uid(db, "ana")
    assert (
        client.patch(
            f"/api/trips/{t['id']}/members/{me}", json={"role": "viewer"}, headers=ana
        ).status_code
        == 409
    )
    assert client.delete(f"/api/trips/{t['id']}/members/{me}", headers=ana).status_code == 409


# ---- B10 capability matrix (single source of truth)
# role -> expected status for each (capability) endpoint. Extended as capabilities gain endpoints.
MATRIX = {
    ("view", "GET /api/trips/{id}"): {
        "organizer": 200,
        "editor": 200,
        "viewer": 200,
        "outsider": 404,
    },
    ("view", "GET /api/trips/{id}/members"): {
        "organizer": 200,
        "editor": 200,
        "viewer": 200,
        "outsider": 404,
    },
    ("manage", "POST /api/trips/{id}/members"): {
        "organizer": 201,
        "editor": 403,
        "viewer": 403,
        "outsider": 404,
    },
}


@pytest.mark.parametrize(("cap", "endpoint"), list(MATRIX))
@pytest.mark.parametrize("role", ["organizer", "editor", "viewer", "outsider"])
def test_b10_capability_matrix(client, ana, beto, carla, dan, cap, endpoint, role):
    t = make_trip(client, ana)
    add(client, ana, t["id"], "beto", "editor")
    add(client, ana, t["id"], "carla", "viewer")
    actor = {"organizer": ana, "editor": beto, "viewer": carla, "outsider": dan}[role]
    method, path = endpoint.split(" ")
    url = path.replace("{id}", t["id"])
    kwargs = {}
    if method == "POST":
        # a fresh target user so organizer success is possible; outsider/others fail before/at authz
        kwargs["json"] = {"email": "dan@example.com", "role": "viewer"}
    r = client.request(method, url, headers=actor, **kwargs)
    assert r.status_code == MATRIX[(cap, endpoint)][role], (cap, endpoint, role, r.text)
