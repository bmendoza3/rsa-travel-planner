import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .errors import AppError, not_found, precondition_required
from .models import Trip, TripMember, User
from .security import decode_token

ROLE_RANK = {"viewer": 1, "editor": 2, "organizer": 3}
# Single source of truth: capability -> minimum role (US-02 B10). Used by every channel.
CAPABILITY_MIN_ROLE = {
    "view": "viewer",
    "plan": "editor",
    "book": "editor",
    "document": "editor",
    "manage": "organizer",
}


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.sessionmaker() as session:
        yield session


def current_user(request: Request, session: Session = Depends(get_session)) -> User:  # noqa: B008
    parts = request.headers.get("authorization", "").split()
    unauthorized = AppError(401, "UNAUTHORIZED", "Missing or invalid credentials.")
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise unauthorized
    user_id = decode_token(request.app.state.settings, parts[1])
    user = session.get(User, user_id) if user_id else None
    if user is None:
        raise unauthorized
    return user


@dataclass
class Access:
    trip: Trip
    role: str
    user: User


def parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def require_trip_role(capability: str) -> Callable[..., Access]:
    min_rank = ROLE_RANK[CAPABILITY_MIN_ROLE[capability]]

    def dependency(
        trip_id: str,
        user: User = Depends(current_user),  # noqa: B008
        session: Session = Depends(get_session),  # noqa: B008
    ) -> Access:
        tid = parse_uuid(trip_id)
        row = (
            session.execute(
                select(Trip, TripMember.role)
                .join(TripMember, TripMember.trip_id == Trip.id)
                .where(Trip.id == tid, TripMember.user_id == user.id)
            ).first()
            if tid
            else None
        )
        if row is None:  # non-members and missing trips are indistinguishable (API1)
            raise not_found("Trip not found.")
        trip, role = row
        if ROLE_RANK[role] < min_rank:
            raise AppError(403, "FORBIDDEN", "Your role does not allow this action.")
        return Access(trip=trip, role=role, user=user)

    return dependency


_IF_MATCH = re.compile(r'^"([1-9][0-9]{0,9})"$')


def if_match_version(request: Request) -> int:
    """Trip version the client edited from (optimistic concurrency, US-06)."""
    raw = request.headers.get("if-match")
    if raw is None:
        raise precondition_required()
    m = _IF_MATCH.match(raw.strip())
    if not m:
        raise AppError(400, "BAD_REQUEST", 'If-Match must be a quoted trip version, e.g. "3".')
    return int(m.group(1))
