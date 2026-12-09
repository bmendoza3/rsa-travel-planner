"""US-09c — trip events over SSE (spec US-09c)."""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import EMAILS, login, make_trip
from docs_helpers import add_item, app_with, book, drain, request_doc


@pytest.fixture
def world(settings, db, ana_for):
    s = settings.model_copy(
        update={"sse_max_seconds": 1.0, "sse_poll_seconds": 0.05, "sse_heartbeat_seconds": 0.1}
    )
    app, clock = app_with(s)
    with TestClient(app) as c:
        ana, beto, carla, dan = ana_for(c), login(c, "beto"), login(c, "carla"), login(c, "dan")
        tid = make_trip(c, ana, destinations=["Lisbon"])["id"]
        for who, role in (("beto", "editor"), ("carla", "viewer")):
            c.post(
                f"/api/trips/{tid}/members", json={"email": EMAILS[who], "role": role}, headers=ana
            )
        yield {
            "app": app,
            "clock": clock,
            "c": c,
            "ana": ana,
            "beto": beto,
            "carla": carla,
            "dan": dan,
            "tid": tid,
        }


def read_stream(w, who="ana", tid=None, last_id=None, timeout=5):
    """Collect SSE frames until the server closes the stream."""
    headers = dict(w[who])
    if last_id is not None:
        headers["Last-Event-ID"] = str(last_id)
    frames, current = [], {}
    with w["c"].stream(
        "GET", f"/api/trips/{tid or w['tid']}/events", headers=headers, timeout=timeout
    ) as r:
        assert r.status_code == 200, r.read()
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line == "":
                if current:
                    frames.append(current)
                current = {}
            elif line.startswith(":"):
                current["comment"] = line[1:].strip()
            else:
                k, _, v = line.partition(":")
                current[k] = v.strip()
    return frames


def events(frames):
    return [f for f in frames if f.get("event") == "invalidate"]


def test_b3_first_frame_is_ready_with_the_cursor_and_no_history_is_replayed(world):
    w = world
    add_item(w["c"], w["ana"], w["tid"])  # happened before connecting
    frames = read_stream(w)
    assert frames[0]["event"] == "ready"
    cursor = json.loads(frames[0]["data"])["lastEventId"]
    assert cursor > 0 and events(frames) == []


def test_b1_b2_b3_changes_stream_in_order_with_minimal_payload(world):
    w = world
    ready = json.loads(read_stream(w)[0]["data"])["lastEventId"]
    add_item(w["c"], w["ana"], w["tid"])
    request_doc(w["c"], w["ana"], w["tid"])
    got = events(read_stream(w, last_id=ready))
    ids = [int(f["id"]) for f in got]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    topics = [json.loads(f["data"])["topic"] for f in got]
    assert "trip" in topics and "documents" in topics
    for f in got:
        data = json.loads(f["data"])
        assert set(data) <= {"topic", "ref", "version"}


def test_b1_booking_and_document_transitions_publish_events(world):
    w = world
    item = add_item(w["c"], w["ana"], w["tid"])
    cursor = json.loads(read_stream(w)[0]["data"])["lastEventId"]
    book(w["c"], w["ana"], w["tid"], item)
    did = request_doc(w["c"], w["ana"], w["tid"]).json()["id"]
    drain(w["app"], w["clock"])
    seen = [json.loads(f["data"]) for f in events(read_stream(w, last_id=cursor))]
    topics = {d["topic"] for d in seen}
    assert {"bookings", "documents"} <= topics
    assert any(d["topic"] == "documents" and d["ref"] == did for d in seen)


def test_b1_member_changes_publish_events(world):
    w = world
    cursor = json.loads(read_stream(w)[0]["data"])["lastEventId"]
    w["c"].delete(f"/api/trips/{w['tid']}/members/{_user_id(w, 'carla')}", headers=w["ana"])
    assert "members" in {
        json.loads(f["data"])["topic"] for f in events(read_stream(w, last_id=cursor))
    }


def _user_id(w, who):
    members = w["c"].get(f"/api/trips/{w['tid']}/members", headers=w["ana"]).json()
    return next(m["userId"] for m in members if m["email"] == EMAILS[who])


def test_b4_resume_replays_only_missed_events(world):
    w = world
    add_item(w["c"], w["ana"], w["tid"])
    first = events(read_stream(w, last_id=0))
    assert first, "events after id 0 are replayed"
    last = int(first[-1]["id"])
    add_item(
        w["c"],
        w["ana"],
        w["tid"],
        "localtours",
        category="activity",
        startsOn="2031-02-11",
        endsOn="2031-02-11",
    )
    again = events(read_stream(w, last_id=last))
    assert again and all(int(f["id"]) > last for f in again)


def test_b4_malformed_last_event_id_is_ignored_not_an_error(world):
    frames = read_stream(world, last_id="not-a-number")
    assert frames[0]["event"] == "ready"


def test_b5_stream_ends_by_itself_and_sends_heartbeats(world):
    t0 = time.monotonic()
    frames = read_stream(world)
    assert 0.5 <= time.monotonic() - t0 < 4
    assert any(f.get("comment") == "heartbeat" for f in frames)


def test_b6_authorization(world):
    w = world
    assert w["c"].get(f"/api/trips/{w['tid']}/events").status_code == 401
    assert w["c"].get(f"/api/trips/{w['tid']}/events", headers=w["dan"]).status_code == 404
    assert read_stream(w, who="carla")[0]["event"] == "ready"


def test_b6_events_never_cross_trips(world):
    w = world
    other = make_trip(w["c"], w["ana"], destinations=["Lisbon"])["id"]
    cursor = json.loads(read_stream(w)[0]["data"])["lastEventId"]
    add_item(w["c"], w["ana"], other)
    assert events(read_stream(w, last_id=cursor)) == []


def test_b6_removed_members_stream_ends_early(world):
    w = world
    result = {}

    def reader():
        t0 = time.monotonic()
        try:
            read_stream(w, who="carla", timeout=10)
        finally:
            result["elapsed"] = time.monotonic() - t0

    w["app"].state.settings.sse_max_seconds = 8.0  # long stream: only revocation can end it early
    thread = threading.Thread(target=reader)
    thread.start()
    time.sleep(0.4)
    w["c"].delete(f"/api/trips/{w['tid']}/members/{_user_id(w, 'carla')}", headers=w["ana"])
    thread.join(timeout=6)
    assert not thread.is_alive() and result["elapsed"] < 5


def test_b2_event_ids_are_unique_and_increasing_under_concurrent_writes(world, db):
    w = world
    items = [add_item(w["c"], w["ana"], w["tid"])]  # one write; then raw concurrent publishes
    from concurrent.futures import ThreadPoolExecutor

    from travel.services.events import publish

    def go(n):
        with w["app"].state.sessionmaker.begin() as s:
            publish(s, w["tid"], "bookings", ref=str(n))

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(go, range(20)))
    ids = (
        db.execute(text("SELECT id FROM trip_events WHERE trip_id=:t ORDER BY id"), {"t": w["tid"]})
        .scalars()
        .all()
    )
    assert ids == sorted(set(ids)) and len(items) == 1
