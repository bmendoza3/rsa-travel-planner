"""JSON representations shared by routers and conflict reporting."""

from typing import Any

from .models import ItineraryItem, Trip, User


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
