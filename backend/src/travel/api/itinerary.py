import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..deps import Access, get_session, if_match_version, parse_uuid, require_trip_role
from ..errors import AppError, invalid, not_found
from ..models import ItineraryItem, Trip, TripChange
from ..providers.client import ProviderClient, ProviderError
from ..services.itinerary import NOTES, ItemView, detect_issues

router = APIRouter(prefix="/api/trips")


class ItemAdd(BaseModel):
    # Only the offer id is accepted; terms always come from the provider (price integrity).
    offerId: str = Field(pattern=r"^[A-Za-z0-9._-]{1,128}$")  # noqa: N815


class OrderIn(BaseModel):
    itemIds: list[str] = Field(max_length=200)  # noqa: N815


def item_out(i: ItineraryItem) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "position": i.position,
        "offerId": i.offer_id,
        "providerId": i.provider_id,
        "category": i.category,
        "title": i.title,
        "description": i.description,
        "destination": i.destination,
        "origin": i.origin,
        "startsAt": i.starts_at.isoformat(),
        "endsAt": i.ends_at.isoformat(),
        "travelers": i.travelers,
        "price": {"amount": f"{i.price:.2f}", "currency": "USD"},
        "offerRevision": i.offer_revision,
        "validUntil": i.valid_until.isoformat(),
        "available": i.available,
        "restrictions": list(i.restrictions),
        "costKind": "estimate",
        "addedAt": i.created_at.isoformat(),
    }


def load_items(session: Session, trip_id: uuid.UUID) -> list[ItineraryItem]:
    return list(
        session.scalars(
            select(ItineraryItem)
            .where(ItineraryItem.trip_id == trip_id)
            .order_by(ItineraryItem.position)
        )
    )


def bump_version(
    session: Session, access: Access, expected: int, action: str, summary: dict[str, object]
) -> int:
    """Atomically advance the trip version iff it still equals `expected`; log the change.

    The UPDATE ... WHERE version = expected is the concurrency guard: of two concurrent writers
    holding the same version, exactly one succeeds (the other re-evaluates after the row lock).
    """
    new_version = session.execute(
        update(Trip)
        .where(Trip.id == access.trip.id, Trip.version == expected)
        .values(version=Trip.version + 1, updated_at=func.now())
        .returning(Trip.version)
    ).scalar()
    if new_version is None:
        session.rollback()
        raise AppError(409, "VERSION_CONFLICT", "The trip changed since you loaded it.")
    session.add(
        TripChange(
            trip_id=access.trip.id,
            version=new_version,
            user_id=access.user.id,
            action=action,
            summary=summary,
        )
    )
    return int(new_version)


def _etag(response: Response, version: int) -> None:
    response.headers["ETag"] = f'"{version}"'


@router.get("/{trip_id}/itinerary")
def get_itinerary(
    request: Request,
    response: Response,
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    session.refresh(access.trip)
    items = load_items(session, access.trip.id)
    views = [
        ItemView(str(i.id), i.position, i.category, i.starts_at, i.ends_at, i.valid_until)
        for i in items
    ]
    now: datetime = request.app.state.clock()
    _etag(response, access.trip.version)
    return {
        "tripId": str(access.trip.id),
        "tripVersion": access.trip.version,
        "items": [item_out(i) for i in items],
        "issues": detect_issues(views, access.trip.starts_on, access.trip.ends_on, now),
        "notes": NOTES,
    }


@router.post("/{trip_id}/itinerary/items", status_code=201)
def add_item(
    body: ItemAdd,
    request: Request,
    response: Response,
    access: Access = Depends(require_trip_role("plan")),  # noqa: B008
    expected: int = Depends(if_match_version),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    s = request.app.state.settings
    client = ProviderClient(s.provider_base_url, s.provider_token, s.provider_timeout_seconds)
    try:
        offer = client.get_offer(body.offerId)
    except ProviderError as exc:
        raise AppError(
            503,
            "PROVIDER_UNAVAILABLE",
            "The provider could not be reached.",
            {"reason": exc.reason},
        ) from None
    if offer is None:
        raise AppError(422, "OFFER_NOT_FOUND", "The provider does not know that offer.")
    if not offer.available:
        raise AppError(409, "OFFER_UNAVAILABLE", "That option is no longer available.")

    new_version = bump_version(
        session,
        access,
        expected,
        "itinerary.item_added",
        {"offerId": offer.id, "title": offer.title},
    )
    position = (
        session.scalar(
            select(func.coalesce(func.max(ItineraryItem.position), 0)).where(
                ItineraryItem.trip_id == access.trip.id
            )
        )
        or 0
    ) + 1
    item = ItineraryItem(
        trip_id=access.trip.id,
        position=position,
        offer_id=offer.id,
        provider_id=offer.providerId,
        category=offer.category,
        title=offer.title,
        description=offer.description,
        destination=offer.destination,
        origin=offer.origin,
        starts_at=datetime.fromisoformat(offer.startsAt),
        ends_at=datetime.fromisoformat(offer.endsAt),
        travelers=offer.travelers,
        price=Decimal(offer.price.amount),
        offer_revision=offer.revision,
        valid_until=datetime.fromisoformat(offer.validUntil),
        available=offer.available,
        restrictions=offer.restrictions,
        added_by=access.user.id,
    )
    session.add(item)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise AppError(
            409, "ALREADY_IN_ITINERARY", "That option is already in the itinerary."
        ) from None
    session.refresh(item)
    _etag(response, new_version)
    return {"item": item_out(item), "tripVersion": new_version}


@router.delete("/{trip_id}/itinerary/items/{item_id}")
def remove_item(
    item_id: str,
    response: Response,
    access: Access = Depends(require_trip_role("plan")),  # noqa: B008
    expected: int = Depends(if_match_version),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    iid = parse_uuid(item_id)
    item = (
        session.scalar(
            select(ItineraryItem).where(
                ItineraryItem.id == iid, ItineraryItem.trip_id == access.trip.id
            )
        )
        if iid
        else None
    )
    if item is None:
        raise not_found("Item not found.")
    removed_position, title = item.position, item.title
    new_version = bump_version(
        session, access, expected, "itinerary.item_removed", {"itemId": item_id, "title": title}
    )
    session.delete(item)
    session.flush()
    session.execute(
        update(ItineraryItem)
        .where(ItineraryItem.trip_id == access.trip.id, ItineraryItem.position > removed_position)
        .values(position=ItineraryItem.position - 1)
    )
    session.commit()
    _etag(response, new_version)
    return {"tripVersion": new_version}


@router.put("/{trip_id}/itinerary/order")
def reorder(
    body: OrderIn,
    response: Response,
    access: Access = Depends(require_trip_role("plan")),  # noqa: B008
    expected: int = Depends(if_match_version),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    items = load_items(session, access.trip.id)
    wanted = [parse_uuid(i) for i in body.itemIds]
    if None in wanted or sorted(map(str, wanted)) != sorted(str(i.id) for i in items):
        raise invalid("itemIds", "must list every item of the itinerary exactly once")
    new_version = bump_version(
        session, access, expected, "itinerary.reordered", {"order": body.itemIds}
    )
    by_id = {i.id: i for i in items}
    for position, item_uuid in enumerate(wanted, start=1):
        by_id[item_uuid].position = position  # type: ignore[index]
    session.commit()
    _etag(response, new_version)
    return {"tripVersion": new_version}
