"""US-09a — Postgres job queue, worker loop and reconciliation sweep (spec US-09a)."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from conftest import FakeClock, make_trip
from travel.main import create_app
from travel.services.queue import PostgresJobQueue
from travel.worker import WorkerContext, enqueue_reconcile_sweep, run_pending

T0 = datetime(2031, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def factory(db):
    return sessionmaker(db.get_bind(), expire_on_commit=False)


@pytest.fixture
def clock():
    return FakeClock(T0)


@pytest.fixture
def queue(clock):
    return PostgresJobQueue(clock, backoff_seconds=10, lease_seconds=60)


def status(db, job_id):
    db.expire_all()
    return db.execute(
        text("SELECT status, attempts, last_error FROM jobs WHERE id = :i"), {"i": job_id}
    ).one()


def test_b1_b3_enqueue_then_claim_runs_the_job(factory, queue):
    with factory.begin() as s:
        job_id = queue.enqueue(s, "demo", {"x": 1})
    with factory.begin() as s:
        job = queue.claim(s, "w1")
    assert (
        job
        and job.id == job_id
        and job.kind == "demo"
        and job.payload == {"x": 1}
        and job.attempts == 1
    )
    with factory.begin() as s:
        assert queue.claim(s, "w2") is None  # already leased


def test_b2_active_dedupe_key_returns_the_same_job(factory, queue, db):
    with factory.begin() as s:
        a = queue.enqueue(s, "demo", {}, dedupe_key="k")
    with factory.begin() as s:
        b = queue.enqueue(s, "demo", {}, dedupe_key="k")
    assert a == b
    with factory.begin() as s:
        job = queue.claim(s, "w")
        queue.complete(s, job.id)
    with factory.begin() as s:
        c = queue.enqueue(s, "demo", {}, dedupe_key="k")  # finished jobs do not block a new one
    assert c != a


def test_b3_concurrent_workers_never_share_a_job(factory, queue):
    with factory.begin() as s:
        ids = {queue.enqueue(s, "demo", {"n": n}) for n in range(5)}
    barrier = threading.Barrier(10)

    def worker(i):
        barrier.wait()
        got = []
        with factory.begin() as s:
            while (job := queue.claim(s, f"w{i}")) is not None:
                got.append(job.id)
        return got

    with ThreadPoolExecutor(10) as pool:
        claimed = [j for part in pool.map(worker, range(10)) for j in part]
    assert sorted(claimed) == sorted(ids)  # each exactly once


def test_b4_expired_lease_makes_a_crashed_job_claimable_again(factory, queue, clock):
    with factory.begin() as s:
        queue.enqueue(s, "demo", {})
    with factory.begin() as s:
        first = queue.claim(s, "crashes")
    clock.now = T0 + timedelta(seconds=61)
    with factory.begin() as s:
        again = queue.claim(s, "rescuer")
    assert again.id == first.id and again.attempts == 2


def test_b5_b7_failure_backs_off_then_dies(factory, queue, clock, db):
    with factory.begin() as s:
        job_id = queue.enqueue(s, "demo", {}, max_attempts=2)
    with factory.begin() as s:
        job = queue.claim(s, "w")
        queue.fail(s, job.id, "boom")
    assert status(db, job_id)[0] == "queued"
    with factory.begin() as s:
        assert queue.claim(s, "w") is None  # run_at is in the future (B7)
    clock.now = T0 + timedelta(seconds=11)
    with factory.begin() as s:
        job = queue.claim(s, "w")
        assert job.attempts == 2
        queue.fail(s, job.id, "boom again")
    st = status(db, job_id)
    assert st[0] == "dead" and st[2] == "boom again"


def test_b6_complete_marks_done(factory, queue, db):
    with factory.begin() as s:
        job_id = queue.enqueue(s, "demo", {})
    with factory.begin() as s:
        queue.complete(s, queue.claim(s, "w").id)
    assert status(db, job_id)[0] == "done"


def test_b8_worker_loop_survives_failing_and_unknown_jobs(factory, queue, clock, db, settings):
    seen = []
    ctx = WorkerContext(
        settings,
        clock,
        queue,
        factory,
        handlers={"ok": lambda s, p, c: seen.append(p["n"]), "boom": _boom},
    )
    with factory.begin() as s:
        bad = queue.enqueue(s, "boom", {}, max_attempts=1)
        unknown = queue.enqueue(s, "nope", {}, max_attempts=1)
        queue.enqueue(s, "ok", {"n": 7})
    assert run_pending(ctx) == 3
    assert seen == [7] and status(db, bad)[0] == "dead" and status(db, unknown)[0] == "dead"
    assert "RuntimeError" in status(db, bad)[2] and "unknown job kind" in status(db, unknown)[2]


def _boom(session, payload, ctx):
    raise RuntimeError("kaboom")


# ---- B9 reconcile sweep (US-08c) ----------------------------------------------------------------------------------------------
def unknown_booking(settings, ana_h, tid):
    body = {"category": "accommodation", "travelers": 2}
    with TestClient(create_app(settings)) as c:
        offer = next(
            o
            for o in c.post(f"/api/trips/{tid}/search", json=body, headers=ana_h).json()["offers"]
            if o["providerId"] == "urban-stays"
        )
        v = c.get(f"/api/trips/{tid}/itinerary", headers=ana_h).json()["tripVersion"]
        item = c.post(
            f"/api/trips/{tid}/itinerary/items",
            json={"offerId": offer["id"]},
            headers={**ana_h, "If-Match": f'"{v}"'},
        ).json()["item"]
    down = create_app(settings.model_copy(update={"provider_base_url": "http://127.0.0.1:1/v1"}))
    t = {
        "itemId": item["id"],
        "expectedOfferRevision": item["offerRevision"],
        "expectedPrice": item["price"],
    }
    with TestClient(down) as c:
        r = c.post(f"/api/trips/{tid}/checkout", json={"items": [t]}, headers=ana_h).json()[
            "results"
        ][0]
    assert r["outcome"] == "unknown"
    return r["booking"]["id"]


def test_b9_sweep_reconciles_old_uncertain_bookings(settings, db, client, ana, factory, queue):
    tid = make_trip(client, ana, destinations=["Lisbon"])["id"]
    bid = unknown_booking(settings, ana, tid)
    clock = FakeClock(datetime.now(UTC) + timedelta(hours=1))
    ctx = WorkerContext(
        settings.model_copy(update={"booking_reconcile_min_age_seconds": 60}), clock, queue, factory
    )
    with factory.begin() as s:
        enqueue_reconcile_sweep(s, queue)
    run_pending(ctx)
    st = db.execute(text("SELECT status FROM bookings WHERE id = :i"), {"i": bid}).scalar()
    assert st == "confirmed"


def test_b9_sweep_leaves_young_bookings_alone(settings, db, client, ana, factory, queue):
    tid = make_trip(client, ana, destinations=["Lisbon"])["id"]
    bid = unknown_booking(settings, ana, tid)
    ctx = WorkerContext(
        settings.model_copy(update={"booking_reconcile_min_age_seconds": 3600}),
        FakeClock(datetime.now(UTC)),
        queue,
        factory,
    )
    with factory.begin() as s:
        enqueue_reconcile_sweep(s, queue)
    run_pending(ctx)
    assert (
        db.execute(text("SELECT status FROM bookings WHERE id = :i"), {"i": bid}).scalar()
        == "unknown"
    )


def test_b9_scheduler_adds_at_most_one_active_sweep(factory, queue, db):
    with factory.begin() as s:
        a = enqueue_reconcile_sweep(s, queue)
    with factory.begin() as s:
        b = enqueue_reconcile_sweep(s, queue)
    assert a == b and db.execute(text("SELECT count(*) FROM jobs")).scalar() == 1
