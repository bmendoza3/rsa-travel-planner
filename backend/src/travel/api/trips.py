import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..deps import Access, current_user, get_session, parse_uuid, require_trip_role
from ..errors import AppError
from ..models import Trip, TripMember, User
from ..schemas import MemberAdd, MemberRoleUpdate, TripCreate

router = APIRouter(prefix="/api/trips")


def trip_out(trip: Trip, role: str) -> dict[str, Any]:
    return {
        "id": str(trip.id),
        "name": trip.name,
        "destinations": list(trip.destinations),
        "startsOn": trip.starts_on.isoformat(),
        "endsOn": trip.ends_on.isoformat(),
        "budget": f"{trip.budget:.2f}",
        "version": trip.version,
        "role": role,
        "createdAt": trip.created_at.isoformat(),
        "updatedAt": trip.updated_at.isoformat(),
    }


def member_out(user: User, role: str) -> dict[str, Any]:
    return {
        "userId": str(user.id),
        "email": user.email,
        "displayName": user.display_name,
        "role": role,
    }


@router.post("", status_code=201)
def create_trip(
    body: TripCreate,
    user: User = Depends(current_user),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    trip = Trip(
        name=body.name,
        destinations=body.destinations,
        starts_on=date.fromisoformat(body.startsOn),
        ends_on=date.fromisoformat(body.endsOn),
        budget=Decimal(body.budget),
        created_by=user.id,
    )
    session.add(trip)
    session.flush()
    session.add(TripMember(trip_id=trip.id, user_id=user.id, role="organizer"))
    session.commit()  # trip + organizer membership are one transaction
    session.refresh(trip)
    return trip_out(trip, "organizer")


@router.get("")
def list_trips(
    user: User = Depends(current_user),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = session.execute(
        select(Trip, TripMember.role)
        .join(TripMember, TripMember.trip_id == Trip.id)
        .where(TripMember.user_id == user.id)
        .order_by(Trip.created_at.desc(), Trip.id.desc())
    ).all()
    return [trip_out(t, r) for t, r in rows]


@router.get("/{trip_id}")
def get_trip(access: Access = Depends(require_trip_role("view"))) -> dict[str, Any]:  # noqa: B008
    return trip_out(access.trip, access.role)


@router.get("/{trip_id}/members")
def list_members(
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> list[dict[str, Any]]:
    rows = session.execute(
        select(User, TripMember.role)
        .join(TripMember, TripMember.user_id == User.id)
        .where(TripMember.trip_id == access.trip.id)
        .order_by(TripMember.created_at, User.id)
    ).all()
    return [member_out(u, r) for u, r in rows]


@router.post("/{trip_id}/members", status_code=201)
def add_member(
    body: MemberAdd,
    access: Access = Depends(require_trip_role("manage")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    target = session.scalar(
        select(User).where(func.lower(User.email) == body.email.strip().lower())
    )
    if target is None:
        raise AppError(404, "USER_NOT_FOUND", "No user with that email.")
    session.add(TripMember(trip_id=access.trip.id, user_id=target.id, role=body.role))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise AppError(
            409, "ALREADY_MEMBER", "The user is already a member of this trip."
        ) from None
    return member_out(target, body.role)


def _target_member(session: Session, trip_id: uuid.UUID, user_id: str) -> tuple[TripMember, User]:
    uid = parse_uuid(user_id)
    row = (
        session.execute(
            select(TripMember, User)
            .join(User, User.id == TripMember.user_id)
            .where(TripMember.trip_id == trip_id, TripMember.user_id == uid)
        ).first()
        if uid
        else None
    )
    if row is None:
        raise AppError(404, "MEMBER_NOT_FOUND", "That user is not a member of this trip.")
    member, user = row
    if member.role == "organizer":
        raise AppError(409, "ORGANIZER_PROTECTED", "The organizer cannot be changed or removed.")
    return member, user


@router.patch("/{trip_id}/members/{user_id}")
def change_role(
    user_id: str,
    body: MemberRoleUpdate,
    access: Access = Depends(require_trip_role("manage")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    member, user = _target_member(session, access.trip.id, user_id)
    member.role = body.role
    session.commit()
    return member_out(user, body.role)


@router.delete("/{trip_id}/members/{user_id}", status_code=204)
def remove_member(
    user_id: str,
    access: Access = Depends(require_trip_role("manage")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> Response:
    member, _ = _target_member(session, access.trip.id, user_id)
    session.delete(member)
    session.commit()
    return Response(status_code=204)
