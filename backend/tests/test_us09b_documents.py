"""US-09b — document generation (spec US-09b)."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import EMAILS, make_trip
from docs_helpers import add_item, app_with, book, drain, get_doc, pdf_text, request_doc, version
from travel.services.documents import ReportLabRenderer


@pytest.fixture
def world(settings, db, ana_for):
    """An app with a controllable clock, a trip with a confirmed stay and a viewer/editor."""
    app, clock = app_with(settings)
    with TestClient(app) as c:
        ana = ana_for(c)
        from conftest import login

        beto, carla = login(c, "beto"), login(c, "carla")
        trip = make_trip(
            c, ana, name="Lisbon & Co <b>trip</b>", destinations=["Lisbon"], budget="2000.00"
        )
        tid = trip["id"]
        for who, role in (("beto", "editor"), ("carla", "viewer")):
            c.post(
                f"/api/trips/{tid}/members", json={"email": EMAILS[who], "role": role}, headers=ana
            )
        item = add_item(c, ana, tid)
        yield {
            "app": app,
            "clock": clock,
            "c": c,
            "ana": ana,
            "beto": beto,
            "carla": carla,
            "tid": tid,
            "item": item,
        }


def download(w, did, who="ana"):
    return w["c"].get(f"/api/trips/{w['tid']}/documents/{did}/download", headers=w[who])


def test_b1_request_returns_immediately_as_queued_with_no_file(world, db):
    w = world
    r = request_doc(w["c"], w["ana"], w["tid"])
    assert r.status_code == 202, r.text
    d = r.json()
    assert (
        d["status"] == "queued"
        and d["tripVersion"] == version(w["c"], w["ana"], w["tid"])
        and d["downloadUrl"] is None
    )
    assert download(w, d["id"]).status_code == 409


def test_b3_b4_b5_generation_produces_a_ready_pdf_with_the_required_content(world, db):
    w = world
    book(w["c"], w["ana"], w["tid"], w["item"])
    d = request_doc(w["c"], w["ana"], w["tid"]).json()
    assert drain(w["app"], w["clock"]) >= 1
    got = get_doc(w["c"], w["ana"], w["tid"], d["id"]).json()
    assert (
        got["status"] == "ready"
        and got["fileSize"] > 0
        and len(got["fileSha256"]) == 64
        and got["downloadUrl"]
    )
    pdf = download(w, d["id"])
    assert (
        pdf.status_code == 200
        and pdf.content.startswith(b"%PDF")
        and len(pdf.content) == got["fileSize"]
    )
    t = pdf_text(pdf.content)
    for needle in (
        w["item"]["title"],
        "Confirmed",
        "USD",
        f"version {d['tripVersion']}",
        "2031-01-01",
        "not guaranteed",
    ):
        assert needle in t, needle
    assert "Lisbon & Co <b>trip</b>" in t  # B10: markup in user text is printed, not interpreted
    assert w["item"]["price"]["amount"] in t


def test_b3_booking_statuses_other_than_confirmed_are_explained(world, mock_provider):
    w = world
    mock_provider.booking_mode(outcome="pending")
    book(w["c"], w["ana"], w["tid"], w["item"])
    d = request_doc(w["c"], w["ana"], w["tid"]).json()
    drain(w["app"], w["clock"])
    t = pdf_text(download(w, d["id"]).content)
    assert "Pending" in t and "estimate" in t.lower()


def test_b2_snapshot_is_frozen_at_request_time(world):
    w = world
    d = request_doc(w["c"], w["ana"], w["tid"]).json()
    extra = add_item(
        w["c"],
        w["ana"],
        w["tid"],
        "localtours",
        category="activity",
        startsOn="2031-02-11",
        endsOn="2031-02-11",
    )
    drain(w["app"], w["clock"])
    t = pdf_text(download(w, d["id"]).content)
    assert w["item"]["title"] in t and extra["title"] not in t


def test_b6_repeated_requests_share_one_active_document(world, db):
    w = world
    a = request_doc(w["c"], w["ana"], w["tid"]).json()["id"]
    b = request_doc(w["c"], w["beto"], w["tid"]).json()["id"]
    assert (
        a == b
        and db.execute(text("SELECT count(*) FROM jobs WHERE kind='document.generate'")).scalar()
        == 1
    )


def test_b6_concurrent_requests_create_one_document(world, db):
    w = world
    barrier = threading.Barrier(6)

    def go(_):
        barrier.wait()
        return request_doc(w["c"], w["ana"], w["tid"]).json()["id"]

    with ThreadPoolExecutor(6) as pool:
        ids = set(pool.map(go, range(6)))
    assert len(ids) == 1


def test_b6_a_new_request_after_ready_creates_a_new_document(world):
    w = world
    a = request_doc(w["c"], w["ana"], w["tid"]).json()["id"]
    drain(w["app"], w["clock"])
    b = request_doc(w["c"], w["ana"], w["tid"]).json()["id"]
    assert a != b
    listed = w["c"].get(f"/api/trips/{w['tid']}/documents", headers=w["ana"]).json()["documents"]
    assert {d["id"] for d in listed} == {a, b}


class ExplodingRenderer:
    calls = 0

    def render(self, snapshot):
        type(self).calls += 1
        raise RuntimeError("renderer exploded")


def test_b7_failure_retries_then_fails_visibly_and_can_be_retried(settings, db, ana_for):
    ExplodingRenderer.calls = 0
    app, clock = app_with(settings, renderer=ExplodingRenderer())
    with TestClient(app) as c:
        ana = ana_for(c)
        tid = make_trip(c, ana, destinations=["Lisbon"])["id"]
        add_item(c, ana, tid)
        d = request_doc(c, ana, tid).json()
        drain(app, clock)
        got = get_doc(c, ana, tid, d["id"]).json()
        assert (
            got["status"] == "failed"
            and got["errorCode"] == "RENDER_FAILED"
            and got["downloadUrl"] is None
        )
        assert ExplodingRenderer.calls == 3
        assert (
            c.get(f"/api/trips/{tid}/documents/{d['id']}/download", headers=ana).status_code == 409
        )
        app.state.renderer = ReportLabRenderer()  # the fault is fixed
        r = c.post(f"/api/trips/{tid}/documents/{d['id']}/retry", headers=ana)
        assert r.status_code == 202 and r.json()["status"] == "queued" and r.json()["id"] == d["id"]
        drain(app, clock)
        assert get_doc(c, ana, tid, d["id"]).json()["status"] == "ready"
        assert (
            c.post(f"/api/trips/{tid}/documents/{d['id']}/retry", headers=ana).status_code == 409
        )  # not failed


def test_b8_interrupted_generation_is_never_ready_and_recovers_after_lease_expiry(world, db):
    from datetime import timedelta

    w = world
    d = request_doc(w["c"], w["ana"], w["tid"]).json()
    queue = w["app"].state.queue
    with w["app"].state.sessionmaker.begin() as s:
        job = queue.claim(
            s, "dies-here"
        )  # worker takes the job and "crashes" before doing anything
        s.execute(text("UPDATE documents SET status='generating' WHERE id=:i"), {"i": d["id"]})
    assert job is not None
    got = get_doc(w["c"], w["ana"], w["tid"], d["id"]).json()
    assert (
        got["status"] == "generating"
        and got["downloadUrl"] is None
        and download(w, d["id"]).status_code == 409
    )
    drain(w["app"])  # lease still valid: nothing to do
    assert get_doc(w["c"], w["ana"], w["tid"], d["id"]).json()["status"] == "generating"
    w["clock"].now += timedelta(seconds=300)
    drain(w["app"], w["clock"])
    assert get_doc(w["c"], w["ana"], w["tid"], d["id"]).json()["status"] == "ready"


def test_b8_rerunning_a_finished_job_is_harmless(world, db):
    w = world
    d = request_doc(w["c"], w["ana"], w["tid"]).json()
    drain(w["app"], w["clock"])
    first = get_doc(w["c"], w["ana"], w["tid"], d["id"]).json()
    with w["app"].state.sessionmaker.begin() as s:  # at-least-once delivery: the same job again
        w["app"].state.queue.enqueue(s, "document.generate", {"documentId": d["id"]})
    drain(w["app"], w["clock"])
    assert get_doc(w["c"], w["ana"], w["tid"], d["id"]).json()["fileSha256"] == first["fileSha256"]


def test_b9_permissions(world):
    w = world
    assert request_doc(w["c"], w["carla"], w["tid"]).status_code == 403
    d = request_doc(w["c"], w["beto"], w["tid"]).json()
    assert get_doc(w["c"], w["carla"], w["tid"], d["id"]).status_code == 200
    assert w["c"].get(f"/api/trips/{w['tid']}/documents", headers=w["carla"]).status_code == 200
    assert (
        w["c"]
        .post(f"/api/trips/{w['tid']}/documents/{d['id']}/retry", headers=w["carla"])
        .status_code
        == 403
    )
