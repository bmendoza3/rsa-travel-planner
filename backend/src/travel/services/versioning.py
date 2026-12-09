"""Optimistic concurrency: the version guard and the conflict explanation (US-06)."""

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..deps import Access
from ..errors import AppError, not_found
from ..models import ItineraryItem, Trip, TripChange, User
from ..serializers import item_out, trip_out
from .events import publish

MAX_CHANGES_REPORTED = 50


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
        raise _conflict(session, access, expected)
    session.add(
        TripChange(
            trip_id=access.trip.id,
            version=new_version,
            user_id=access.user.id,
            action=action,
            summary=summary,
        )
    )
    publish(session, access.trip.id, "trip", version=int(new_version))
    return int(new_version)


def _conflict(session: Session, access: Access, expected: int) -> AppError:
    """Explain what changed since the version the caller edited from (members only)."""
    trip = session.get(Trip, access.trip.id)
    if trip is None:  # deleted concurrently
        return not_found("Trip not found.")
    session.refresh(trip)
    rows = session.execute(
        select(TripChange, User.display_name)
        .join(User, User.id == TripChange.user_id)
        .where(TripChange.trip_id == trip.id, TripChange.version > expected)
        .order_by(TripChange.version)
        .limit(MAX_CHANGES_REPORTED + 1)
    ).all()
    items = session.scalars(
        select(ItineraryItem)
        .where(ItineraryItem.trip_id == trip.id)
        .order_by(ItineraryItem.position)
    ).all()
    details: dict[str, object] = {
        "yourVersion": expected,
        "currentVersion": trip.version,
        "changesSince": [
            {
                "version": c.version,
                "action": c.action,
                "summary": c.summary,
                "at": c.created_at.isoformat(),
                "actor": {"userId": str(c.user_id), "displayName": name},
            }
            for c, name in rows[:MAX_CHANGES_REPORTED]
        ],
        "truncated": len(rows) > MAX_CHANGES_REPORTED,
        "current": {"trip": trip_out(trip, access.role), "items": [item_out(i) for i in items]},
    }
    return AppError(409, "VERSION_CONFLICT", "The trip changed since you loaded it.", details)
