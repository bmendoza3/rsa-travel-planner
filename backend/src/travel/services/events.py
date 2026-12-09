"""Append-only invalidation events, written in the same transaction as the change."""

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..models import TripEvent


def publish(
    session: Session,
    trip_id: uuid.UUID | str,
    topic: str,
    ref: str | None = None,
    version: int | None = None,
) -> None:
    """Insert an event; a per-trip advisory lock keeps ids in commit order for that trip."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:t, 0))"), {"t": str(trip_id)}
    )
    session.add(TripEvent(trip_id=uuid.UUID(str(trip_id)), topic=topic, ref=ref, version=version))
    session.flush()
