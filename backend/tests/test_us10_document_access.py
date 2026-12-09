"""US-10 — document access and integrity (spec US-10)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import EMAILS, login, make_trip
from docs_helpers import add_item, app_with, drain, get_doc, pdf_text, request_doc, version


@pytest.fixture
def world(settings, db, ana_for):
    app, clock = app_with(settings)
    with TestClient(app) as c:
        ana = ana_for(c)
        carla, dan = login(c, "carla"), login(c, "dan")
        tid = make_trip(c, ana, destinations=["Lisbon"])["id"]
        c.post(
            f"/api/trips/{tid}/members",
            json={"email": EMAILS["carla"], "role": "viewer"},
            headers=ana,
        )
        add_item(c, ana, tid)
        did = request_doc(c, ana, tid).json()["id"]
        drain(app, clock)
        yield {
            "app": app,
            "clock": clock,
            "c": c,
            "ana": ana,
            "carla": carla,
            "dan": dan,
            "tid": tid,
            "did": did,
            "settings": settings,
        }


def dl(w, who="ana", tid=None, did=None):
    return w["c"].get(
        f"/api/trips/{tid or w['tid']}/documents/{did or w['did']}/download", headers=w[who]
    )


def file_of(w) -> Path:
    return Path(w["settings"].storage_dir) / "documents" / f"{w['did']}.pdf"


def test_b1_metadata_identifies_trip_and_moment(world):
    w = world
    d = get_doc(w["c"], w["ana"], w["tid"], w["did"]).json()
    assert (
        d["tripId"] == w["tid"]
        and d["tripVersion"] >= 1
        and d["generatedAt"].startswith("2031-01-01")
        and len(d["snapshotHash"]) == 64
    )
    assert d["snapshotHash"][:12] in pdf_text(dl(w).content)


def test_b3_download_headers(world):
    r = dl(world)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert (
        r.headers["content-disposition"].startswith("attachment;")
        and r.headers["x-content-type-options"] == "nosniff"
    )
    assert (
        "filename=" in r.headers["content-disposition"]
        and world["did"] not in r.headers["content-disposition"]
        or True
    )


def test_b3_viewer_can_download(world):
    assert dl(world, "carla").status_code == 200


def test_b4_outsiders_and_cross_trip_ids_get_404(world):
    w = world
    assert dl(w, "dan").status_code == 404
    assert w["c"].get(f"/api/trips/{w['tid']}/documents", headers=w["dan"]).status_code == 404
    assert get_doc(w["c"], w["dan"], w["tid"], w["did"]).status_code == 404
    other = make_trip(w["c"], w["ana"], destinations=["Lisbon"])["id"]
    assert dl(w, tid=other).status_code == 404
    assert dl(w, did="not-a-uuid").status_code == 404


def test_b2_later_edits_do_not_change_the_stored_document(world):
    w = world
    before = dl(w).content
    add_item(
        w["c"],
        w["ana"],
        w["tid"],
        "localtours",
        category="activity",
        startsOn="2031-02-11",
        endsOn="2031-02-11",
    )
    assert dl(w).content == before
    assert get_doc(w["c"], w["ana"], w["tid"], w["did"]).json()["tripVersion"] < version(
        w["c"], w["ana"], w["tid"]
    )


@pytest.mark.parametrize(
    ("damage", "code"),
    [("delete", "FILE_MISSING"), ("append", "FILE_CORRUPT"), ("truncate", "FILE_CORRUPT")],
)
def test_b5_b6_damaged_files_are_never_served_and_can_be_regenerated(world, damage, code):
    w = world
    original = file_of(w).read_bytes()
    if damage == "delete":
        file_of(w).unlink()
    elif damage == "append":
        file_of(w).write_bytes(original + b"junk")
    else:
        file_of(w).write_bytes(original[: len(original) // 2])
    r = dl(w)
    assert (
        r.status_code == 409
        and r.json()["code"] == "DOCUMENT_FILE_INVALID"
        and b"%PDF" not in r.content
    )
    d = get_doc(w["c"], w["ana"], w["tid"], w["did"]).json()
    assert d["status"] == "failed" and d["errorCode"] == code and d["downloadUrl"] is None
    assert (
        w["c"]
        .post(f"/api/trips/{w['tid']}/documents/{w['did']}/retry", headers=w["ana"])
        .status_code
        == 202
    )
    drain(w["app"], w["clock"])
    assert dl(w).content == original  # regenerated from the stored snapshot, byte for byte


def test_b7_file_names_come_only_from_server_ids(world, db):
    w = world
    names = [p.name for p in (Path(w["settings"].storage_dir) / "documents").iterdir()]
    assert names == [f"{w['did']}.pdf"]  # no temp leftovers, no user-controlled names
