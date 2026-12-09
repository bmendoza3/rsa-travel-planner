import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import Access, get_session, require_trip_role
from ..models import ACTIVE_BOOKING_STATUSES, Booking, ItineraryItem
from ..services.bookings import money

router = APIRouter(prefix="/api/trips")

NOTES = [
    "All amounts are USD; no currency conversion is performed.",
    "Provider prices cover the whole option for its stated travelers: "
    "they are not per-person or per-night prices and are never multiplied or divided.",
    "Money uses exact decimal arithmetic with 2 decimals; totals are exact sums, "
    "so no rounding is applied. usedPercent is rounded half-up to 1 decimal.",
    "Only bookings the provider confirmed count as confirmed. Pending, unknown and failed bookings "
    "are shown as estimates (using the saved quote) with their booking status.",
    "Confirmed amounts are the provider's accepted prices; "
    "they do not change if the offer price changes later.",
]
ZERO = Decimal("0.00")


@router.get("/{trip_id}/budget")
def get_budget(
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    items = session.scalars(
        select(ItineraryItem)
        .where(ItineraryItem.trip_id == access.trip.id)
        .order_by(ItineraryItem.position)
    ).all()
    latest: dict[uuid.UUID, Booking] = {}
    for row in session.scalars(
        select(Booking)
        .where(Booking.trip_id == access.trip.id, Booking.item_id.is_not(None))
        .order_by(Booking.created_at)
    ):
        if row.item_id is not None:
            latest[row.item_id] = row  # the most recent intent for the item decides
    lines: list[dict[str, Any]] = []
    confirmed = estimated = ZERO
    for item in items:
        b = latest.get(item.id)
        is_confirmed = b is not None and b.status == "confirmed" and b.accepted_price is not None
        amount = (
            b.accepted_price if is_confirmed and b and b.accepted_price is not None else item.price
        )
        if is_confirmed:
            confirmed += amount
        else:
            estimated += amount
        line: dict[str, Any] = {
            "itemId": str(item.id),
            "title": item.title,
            "category": item.category,
            "travelers": item.travelers,
            "amount": money(amount),
            "kind": "confirmed" if is_confirmed else "estimate",
            "bookingStatus": b.status
            if b and b.status in (*ACTIVE_BOOKING_STATUSES, "failed")
            else None,
        }
        if is_confirmed and amount != item.price:
            line["quotedAmount"] = money(item.price)
        lines.append(line)
    total = confirmed + estimated
    budget = access.trip.budget or ZERO
    percent = (
        (total / budget * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if budget > 0
        else Decimal("0.0")
    )
    return {
        "tripId": str(access.trip.id),
        "currency": "USD",
        "lines": lines,
        "confirmedTotal": money(confirmed),
        "estimatedTotal": money(estimated),
        "total": money(total),
        "budget": money(budget),
        "remaining": money(budget - total),
        "status": "over" if total > budget else "within",
        "usedPercent": str(percent),
        "notes": NOTES,
    }
