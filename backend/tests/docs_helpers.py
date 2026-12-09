"""Shared helpers for document tests."""

from datetime import UTC, datetime, timedelta
from io import BytesIO

from pypdf import PdfReader

from conftest import FakeClock
from travel.main import create_app
from travel.worker import context_from_app, run_pending

T0 = datetime(2031, 1, 1, 12, 0, tzinfo=UTC)


def match(h, v):
    return {**h, "If-Match": f'"{v}"'}


def version(client, h, tid):
    return client.get(f"/api/trips/{tid}/itinerary", headers=h).json()["tripVersion"]


def add_item(client, h, tid, provider="urban-stays", **q):
    body = {"category": "accommodation", "travelers": 2, **q}
    offer = next(
        o
        for o in client.post(f"/api/trips/{tid}/search", json=body, headers=h).json()["offers"]
        if o["providerId"] == provider
    )
    r = client.post(
        f"/api/trips/{tid}/itinerary/items",
        json={"offerId": offer["id"]},
        headers=match(h, version(client, h, tid)),
    )
    assert r.status_code == 201, r.text
    return r.json()["item"]


def book(client, h, tid, item):
    t = {
        "itemId": item["id"],
        "expectedOfferRevision": item["offerRevision"],
        "expectedPrice": item["price"],
    }
    return client.post(f"/api/trips/{tid}/checkout", json={"items": [t]}, headers=h).json()[
        "results"
    ][0]


def request_doc(client, h, tid):
    return client.post(f"/api/trips/{tid}/documents", headers=h)


def get_doc(client, h, tid, did):
    return client.get(f"/api/trips/{tid}/documents/{did}", headers=h)


def drain(app, clock=None, rounds=6):
    """Run the worker until the queue is empty, moving the clock past retry backoffs."""
    ctx = context_from_app(app)
    total = 0
    for _ in range(rounds):
        total += run_pending(ctx)
        if clock is not None:
            clock.now += timedelta(seconds=60)
    return total


def pdf_text(data: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(BytesIO(data)).pages)


def app_with(settings, **kw):
    clock = kw.pop("clock", FakeClock(T0))
    return create_app(settings, clock=clock, **kw), clock
