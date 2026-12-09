import uuid
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..deps import Access, get_session, parse_uuid, require_trip_role
from ..errors import invalid, not_found
from ..models import ACTIVE_BOOKING_STATUSES, Booking, Checkout, ItineraryItem
from ..providers.client import ProviderClient, ProviderError
from ..services.bookings import (
    NEXT_STEPS,
    OUTCOMES,
    booking_out,
    money,
    new_intent,
    reconcile,
    submit,
)
from ..services.events import publish

router = APIRouter(prefix="/api/trips")
AMOUNT = r"^(0|[1-9][0-9]*)\.[0-9]{2}$"


class MoneyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: str = Field(pattern=AMOUNT, max_length=20)
    currency: Literal["USD"]


class CheckoutItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    itemId: str = Field(max_length=64)  # noqa: N815
    expectedOfferRevision: str = Field(min_length=1, max_length=256)  # noqa: N815
    expectedPrice: MoneyIn  # noqa: N815


class CheckoutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[CheckoutItem] = Field(min_length=1, max_length=20)


def _client(request: Request) -> ProviderClient:
    s = request.app.state.settings
    return ProviderClient(s.provider_base_url, s.provider_token, s.provider_timeout_seconds)


def _retry_policy(request: Request) -> tuple[int, float, Any]:
    s = request.app.state.settings
    return s.booking_max_attempts, s.booking_retry_backoff_seconds, request.app.state.sleep


def _active(session: Session, trip_id: uuid.UUID) -> dict[uuid.UUID, Booking]:
    rows = session.scalars(
        select(Booking).where(
            Booking.trip_id == trip_id, Booking.status.in_(ACTIVE_BOOKING_STATUSES)
        )
    )
    return {b.item_id: b for b in rows if b.item_id is not None}


@router.get("/{trip_id}/booking-review")
def booking_review(
    request: Request,
    access: Access = Depends(require_trip_role("book")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    """Read-only: compare each unbooked item's saved quote with the provider's current one."""
    client = _client(request)
    active = _active(session, access.trip.id)
    items = session.scalars(
        select(ItineraryItem)
        .where(ItineraryItem.trip_id == access.trip.id)
        .order_by(ItineraryItem.position)
    ).all()
    reviewed: list[dict[str, Any]] = []
    booked: list[dict[str, Any]] = []
    for item in items:
        if item.id in active:
            b = active[item.id]
            booked.append({"itemId": str(item.id), "bookingId": str(b.id), "status": b.status})
            continue
        saved = {
            "offerRevision": item.offer_revision,
            "price": money(item.price),
            "validUntil": item.valid_until.isoformat(),
        }
        entry: dict[str, Any] = {
            "itemId": str(item.id),
            "title": item.title,
            "saved": saved,
            "current": None,
            "delta": None,
            "reason": None,
        }
        try:
            offer = client.get_offer(item.offer_id)
        except ProviderError as exc:
            entry.update(status="check_failed", reason=exc.reason)
        else:
            if offer is None:
                entry["status"] = "not_found"
            else:
                entry["current"] = {
                    "offerRevision": offer.revision,
                    "price": offer.price.model_dump(),
                    "validUntil": offer.validUntil,
                    "available": offer.available,
                }
                current_price = Decimal(offer.price.amount)
                if not offer.available:
                    entry["status"] = "unavailable"
                elif current_price != item.price:
                    entry["status"] = "price_changed"
                    entry["delta"] = f"{current_price - item.price:.2f}"
                else:
                    entry["status"] = "ready"
        reviewed.append(entry)
    return {"tripId": str(access.trip.id), "items": reviewed, "alreadyBooked": booked}


@router.post("/{trip_id}/checkout")
def checkout(
    body: CheckoutIn,
    request: Request,
    access: Access = Depends(require_trip_role("book")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    ids: list[uuid.UUID] = []
    for entry in body.items:
        parsed = parse_uuid(entry.itemId)
        if parsed is None:
            raise invalid("items.itemId", "must be an item id")
        ids.append(parsed)
    if len(set(ids)) != len(ids):
        raise invalid("items", "each item may appear only once")
    found = {
        i.id: i
        for i in session.scalars(
            select(ItineraryItem).where(
                ItineraryItem.trip_id == access.trip.id, ItineraryItem.id.in_(ids)
            )
        )
    }
    if len(found) != len(ids):
        raise not_found("Item not found.")

    record = Checkout(trip_id=access.trip.id, user_id=access.user.id, item_count=len(ids))
    session.add(record)
    session.flush()
    pending: list[tuple[uuid.UUID, Booking]] = []
    results: dict[uuid.UUID, dict[str, Any]] = {}
    for entry, item_id in zip(body.items, ids, strict=True):
        intent = new_intent(
            access.trip.id,
            record.id,
            access.user.id,
            item_id,
            found[item_id].title,
            found[item_id].offer_id,
            entry.expectedOfferRevision,
            Decimal(entry.expectedPrice.amount),
        )
        try:
            with session.begin_nested():  # the partial unique index is the double-booking guard
                session.add(intent)
                session.flush()
                publish(session, access.trip.id, "bookings", ref=str(intent.id))
        except IntegrityError:
            results[item_id] = {
                "outcome": "already_active",
                "nextSteps": NEXT_STEPS["already_active"],
            }
            continue
        pending.append((item_id, intent))
    session.commit()  # every intent is durable before the first provider call

    client = _client(request)
    for item_id, intent in pending:
        results[item_id] = submit(session, client, intent, *_retry_policy(request))
    for item_id, extra in results.items():
        if extra["outcome"] == "already_active":
            existing = _active(session, access.trip.id).get(item_id)
            extra["booking"] = booking_out(existing) if existing else None
    out: list[dict[str, Any]] = []
    by_item = {i: b for i, b in pending}
    for item_id in ids:
        r = results[item_id]
        if item_id in by_item:
            r["booking"] = booking_out(by_item[item_id])
        out.append({"itemId": str(item_id), **r})
    summary = {o: sum(1 for r in out if r["outcome"] == o) for o in OUTCOMES}
    return {"checkoutId": str(record.id), "results": out, "summary": summary}


@router.get("/{trip_id}/bookings")
def list_bookings(
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    rows = session.scalars(
        select(Booking).where(Booking.trip_id == access.trip.id).order_by(Booking.created_at)
    )
    return {"bookings": [booking_out(b) for b in rows]}


@router.get("/{trip_id}/bookings/{booking_id}")
def get_booking(
    booking_id: str,
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    bid = parse_uuid(booking_id)
    row = (
        session.scalar(select(Booking).where(Booking.id == bid, Booking.trip_id == access.trip.id))
        if bid
        else None
    )
    if row is None:
        raise not_found("Booking not found.")
    return booking_out(row)


@router.post("/{trip_id}/bookings/{booking_id}/refresh")
def refresh_booking(
    booking_id: str,
    request: Request,
    access: Access = Depends(require_trip_role("book")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    bid = parse_uuid(booking_id)
    row = (
        session.scalar(select(Booking).where(Booking.id == bid, Booking.trip_id == access.trip.id))
        if bid
        else None
    )
    if row is None:
        raise not_found("Booking not found.")
    outcome = reconcile(session, _client(request), row, *_retry_policy(request))
    session.refresh(row)
    return {
        "booking": booking_out(row),
        "refresh": {"result": outcome["result"]},
        "nextSteps": outcome["nextSteps"],
    }
