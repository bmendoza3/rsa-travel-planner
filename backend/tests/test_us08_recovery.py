"""US-08a retries and US-08b reconciliation (specs US-08a, US-08b)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import EMAILS, make_trip
from travel.main import create_app


def match(h, v):
    return {**h, "If-Match": f'"{v}"'}


def version(client, h, tid):
    return client.get(f"/api/trips/{tid}/itinerary", headers=h).json()["tripVersion"]


@pytest.fixture
def tid(client, ana, beto, carla):
    tid = make_trip(client, ana, destinations=["Lisbon"])["id"]
    for who, role in (("beto", "editor"), ("carla", "viewer")):
        client.post(
            f"/api/trips/{tid}/members", json={"email": EMAILS[who], "role": role}, headers=ana
        )
    return tid


@pytest.fixture
def stay(client, ana, tid):
    body = {"category": "accommodation", "travelers": 2}
    offer = next(
        o
        for o in client.post(f"/api/trips/{tid}/search", json=body, headers=ana).json()["offers"]
        if o["providerId"] == "urban-stays"
    )
    r = client.post(
        f"/api/trips/{tid}/itinerary/items",
        json={"offerId": offer["id"]},
        headers=match(ana, version(client, ana, tid)),
    )
    return r.json()["item"]


def terms(item, **over):
    t = {
        "itemId": item["id"],
        "expectedOfferRevision": item["offerRevision"],
        "expectedPrice": item["price"],
    }
    t.update(over)
    return t


class Sleeper:
    """Injected in place of time.sleep: records pauses and can run a hook between attempts."""

    def __init__(self, hook=None):
        self.calls = []
        self.hook = hook

    def __call__(self, seconds):
        self.calls.append(seconds)
        if self.hook:
            self.hook(len(self.calls))


@pytest.fixture
def slow_app(settings):
    """App with a short provider timeout (lost-response tests) and a recording sleeper."""

    def build(sleeper=None, timeout=0.3, **over):
        s = settings.model_copy(
            update={
                "provider_timeout_seconds": timeout,
                "booking_retry_backoff_seconds": 0.01,
                **over,
            }
        )
        return create_app(s, sleep=sleeper or Sleeper())

    return build


def checkout(c, h, tid, item):
    r = c.post(f"/api/trips/{tid}/checkout", json={"items": [terms(item)]}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["results"][0]


def db_row(db, tid):
    return db.execute(
        text(
            "SELECT status, attempts, client_reference, idempotency_key FROM bookings WHERE trip_id = :t"
        ),
        {"t": tid},
    ).one()


# ---- US-08a ------------------------------------------------------------------------------------------------------
def test_a_b3_transient_outage_then_success_is_one_confirmed_booking(
    slow_app, db, ana, tid, stay, mock_provider
):
    mock_provider.booking_mode(behavior="unavailable")
    sleeper = Sleeper(hook=lambda n: mock_provider.booking_mode(behavior="ok"))
    with TestClient(slow_app(sleeper)) as c:
        x = checkout(c, ana, tid, stay)
    assert x["outcome"] == "confirmed" and x["booking"]["attempts"] == 2
    status, attempts, ref, _ = db_row(db, tid)
    assert (status, attempts) == ("confirmed", 2) and mock_provider.booking_by_reference(ref)[
        "status"
    ] == "confirmed"
    assert len(sleeper.calls) == 1


def test_a_b2_lost_response_is_replayed_not_duplicated(slow_app, db, ana, tid, stay, mock_provider):
    mock_provider.booking_mode(behavior="lose_response", delayMs=900)
    sleeper = Sleeper(hook=lambda n: mock_provider.booking_mode(behavior="ok"))
    with TestClient(slow_app(sleeper)) as c:
        x = checkout(c, ana, tid, stay)
    assert x["outcome"] == "confirmed"
    status, attempts, ref, key = db_row(db, tid)
    assert attempts == 2 and mock_provider.booking_by_reference(ref)["status"] == "confirmed"
    import httpx

    # the replay hit the same booking: the provider holds exactly one for our reference
    assert (
        httpx.get(
            f"{mock_provider.url}/bookings/by-reference/{ref}",
            headers={"Authorization": "Bearer travel-demo-token"},
        ).status_code
        == 200
    )


def test_a_b1_b4_exhaustion_is_unknown_with_the_same_key_every_time(
    settings, db, ana, tid, stay, fake_provider
):
    fake = fake_provider(503, {"code": "X", "message": "x"})
    sleeper = Sleeper()
    app = create_app(
        settings.model_copy(
            update={"provider_base_url": fake.url, "booking_retry_backoff_seconds": 0.01}
        ),
        sleep=sleeper,
    )
    with TestClient(app) as c:
        x = checkout(c, ana, tid, stay)
    assert x["outcome"] == "unknown" and x["booking"]["attempts"] == 3
    posts = [r for r in fake.requests if r["method"] == "POST"]
    assert len(posts) == 3 and len({r["idempotency_key"] for r in posts}) == 1
    assert len({r["body"]["clientReference"] for r in posts}) == 1
    assert len(sleeper.calls) == 2 and sleeper.calls == sorted(sleeper.calls)
    assert db_row(db, tid)[:2] == ("unknown", 3)


def test_a_b5_definitive_rejections_are_not_retried(slow_app, db, ana, tid, stay, mock_provider):
    mock_provider.booking_mode(behavior="rate_limited")
    sleeper = Sleeper()
    with TestClient(slow_app(sleeper)) as c:
        x = checkout(c, ana, tid, stay)
    assert x["booking"]["attempts"] == 1 and x["outcome"] == "failed" and sleeper.calls == []


# ---- US-08b ------------------------------------------------------------------------------------------------------
def refresh(c, h, tid, booking_id):
    return c.post(f"/api/trips/{tid}/bookings/{booking_id}/refresh", headers=h)


def make_unknown_lost(slow_app, ana, tid, stay, mock_provider):
    """All attempts time out while the provider *did* accept the booking."""
    mock_provider.booking_mode(behavior="lose_response", delayMs=900)
    with TestClient(slow_app(booking_max_attempts=1)) as c:
        x = checkout(c, ana, tid, stay)
    assert x["outcome"] == "unknown"
    mock_provider.booking_mode(behavior="ok")
    import time

    time.sleep(1.0)  # let the slow provider handlers finish
    return x["booking"]["id"]


def test_b_b2_lost_response_reconciles_to_confirmed_without_new_booking(
    slow_app, client, db, ana, tid, stay, mock_provider
):
    bid = make_unknown_lost(slow_app, ana, tid, stay, mock_provider)
    ref_before = db_row(db, tid)[2]
    r = refresh(client, ana, tid, bid)
    assert r.status_code == 200, r.text
    assert (
        r.json()["booking"]["status"] == "confirmed" and r.json()["refresh"]["result"] == "updated"
    )
    assert r.json()["booking"]["acceptedPrice"] == stay["price"]
    assert db_row(db, tid)[2] == ref_before


def test_b_b4_not_visible_is_resubmitted_with_the_same_intent(
    slow_app, client, db, ana, tid, stay, mock_provider
):
    mock_provider.booking_mode(behavior="unavailable")
    with TestClient(slow_app()) as c:
        x = checkout(c, ana, tid, stay)
    assert x["outcome"] == "unknown"
    _, _, ref, key = db_row(db, tid)
    assert mock_provider.booking_by_reference(ref) is None
    mock_provider.booking_mode(behavior="ok")
    r = refresh(client, ana, tid, x["booking"]["id"])
    assert (
        r.json()["booking"]["status"] == "confirmed"
        and r.json()["refresh"]["result"] == "resubmitted"
    )
    assert (
        db_row(db, tid)[3] == key
        and mock_provider.booking_by_reference(ref)["status"] == "confirmed"
    )


def test_b_b4_resubmit_after_price_change_never_books_silently(
    slow_app, client, db, ana, tid, stay, mock_provider
):
    mock_provider.booking_mode(behavior="unavailable")
    with TestClient(slow_app()) as c:
        x = checkout(c, ana, tid, stay)
    mock_provider.booking_mode(behavior="ok")
    mock_provider.set_offer(stay["offerId"], price="888.00")
    r = refresh(client, ana, tid, x["booking"]["id"])
    b = r.json()["booking"]
    assert b["status"] == "failed" and b["failure"]["code"] == "OFFER_CHANGED"
    assert mock_provider.booking_by_reference(db_row(db, tid)[2]) is None


def test_b_b2_pending_follows_the_provider(client, db, ana, tid, stay, mock_provider):
    mock_provider.booking_mode(outcome="pending")
    bid = checkout(client, ana, tid, stay)["booking"]["id"]
    assert refresh(client, ana, tid, bid).json()["booking"]["status"] == "pending"
    mock_provider.resolve("confirmed")
    assert refresh(client, ana, tid, bid).json()["booking"]["status"] == "confirmed"


def test_b_b2_pending_can_become_failed_with_reason(client, ana, tid, stay, mock_provider):
    mock_provider.booking_mode(outcome="pending")
    bid = checkout(client, ana, tid, stay)["booking"]["id"]
    mock_provider.resolve(
        "failed", failure={"code": "SUPPLIER_REJECTED", "message": "No rooms left."}
    )
    b = refresh(client, ana, tid, bid).json()["booking"]
    assert b["status"] == "failed" and b["failure"] == {
        "code": "SUPPLIER_REJECTED",
        "message": "No rooms left.",
    }


def test_b_b1_b3_terminal_bookings_are_untouched_and_cause_no_provider_call(
    settings, client, ana, tid, stay, fake_provider
):
    bid = checkout(client, ana, tid, stay)["booking"]["id"]
    fake = fake_provider(503, {})
    with TestClient(create_app(settings.model_copy(update={"provider_base_url": fake.url}))) as c:
        r = refresh(c, ana, tid, bid)
    assert (
        r.json()["booking"]["status"] == "confirmed"
        and r.json()["refresh"]["result"] == "unchanged"
    )
    assert fake.requests == []


def test_b_b5_provider_down_keeps_state_and_says_so(
    slow_app, client, db, ana, tid, stay, mock_provider
):
    bid = make_unknown_lost(slow_app, ana, tid, stay, mock_provider)
    mock_provider.reads_mode("unavailable")
    r = refresh(client, ana, tid, bid)
    assert r.status_code == 200
    assert (
        r.json()["booking"]["status"] == "unknown"
        and r.json()["refresh"]["result"] == "provider_unavailable"
    )
    assert r.json()["nextSteps"]


def test_b_b6_mismatched_provider_record_is_ignored(
    settings, slow_app, client, db, ana, tid, stay, mock_provider, fake_provider
):
    bid = make_unknown_lost(slow_app, ana, tid, stay, mock_provider)
    _, _, ref, _ = db_row(db, tid)
    other = mock_provider.booking_by_reference(ref)
    other["clientReference"] = "someone-elses"
    fake = fake_provider(200, other)
    with TestClient(create_app(settings.model_copy(update={"provider_base_url": fake.url}))) as c:
        r = refresh(c, ana, tid, bid)
    assert (
        r.json()["refresh"]["result"] == "bad_provider_response"
        and r.json()["booking"]["status"] == "unknown"
    )


def test_b_stuck_submitting_is_reconciled(client, db, ana, tid, stay, mock_provider):
    bid = checkout(client, ana, tid, stay)["booking"]["id"]
    db.execute(
        text(
            "UPDATE bookings SET status='submitting', accepted_offer=NULL, accepted_price=NULL, provider_booking_id=NULL WHERE id=:i"
        ),
        {"i": bid},
    )
    db.commit()
    b = refresh(client, ana, tid, bid).json()["booking"]
    assert b["status"] == "confirmed"


def test_b_b8_permissions(client, ana, beto, carla, dan, tid, stay):
    bid = checkout(client, ana, tid, stay)["booking"]["id"]
    assert refresh(client, carla, tid, bid).status_code == 403
    assert refresh(client, dan, tid, bid).status_code == 404
    assert refresh(client, beto, tid, bid).status_code == 200
    other = make_trip(client, ana, destinations=["Lisbon"])["id"]
    assert refresh(client, ana, other, bid).status_code == 404
    assert refresh(client, ana, tid, "not-a-uuid").status_code == 404
