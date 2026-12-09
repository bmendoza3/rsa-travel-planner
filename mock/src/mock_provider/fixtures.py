"""Deterministic fixture catalog. All data is derived from the controllable clock.

Documented simplifications: dates/times are UTC (no timezone arithmetic); three destinations,
four origins, two suppliers per category.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from math import ceil
from typing import Any

SUPPLIERS: dict[str, str] = {
    "skyline-air": "transport",
    "rail-iberia": "transport",
    "staywell": "accommodation",
    "urban-stays": "accommodation",
    "localtours": "activity",
    "adventura": "activity",
}
DESTINATIONS = {"lisbon": "Lisbon", "barcelona": "Barcelona", "santiago": "Santiago"}
ORIGINS = {"madrid": "Madrid", "lisbon": "Lisbon", "barcelona": "Barcelona", "santiago": "Santiago"}
MAX_WINDOW_DAYS = 90
VALIDITY = timedelta(hours=1)
CENT = Decimal("0.01")

_ACTIVITIES = {
    "localtours": [
        ("City walking tour", 10, "25.00"),
        ("Food tasting", 12, "55.00"),
        ("Sunset cruise", 17, "40.00"),
    ],
    "adventura": [
        ("Kayak excursion", 9, "60.00"),
        ("Bike tour", 11, "35.00"),
        ("Day hike", 8, "30.00"),
    ],
}
_LODGING_NAME = {"staywell": "Staywell Hotel", "urban-stays": "Urban Stays Apartments"}
_NIGHTLY = {"staywell": Decimal("120.00"), "urban-stays": Decimal("95.00")}
_RESTRICTIONS = {
    "skyline-air": ["Non-refundable", "Cabin bag only"],
    "rail-iberia": ["Changes allowed with fee"],
    "staywell": ["Free cancellation until 48h before check-in"],
    "urban-stays": ["Non-refundable", "Breakfast not included"],
    "localtours": ["Minimum age 6"],
    "adventura": ["Minimum age 12", "Weather dependent"],
}


def _money(value: Decimal) -> dict[str, str]:
    return {"amount": f"{value.quantize(CENT, rounding=ROUND_HALF_UP):.2f}", "currency": "USD"}


def _fare(provider: str, origin: str, destination: str) -> Decimal:
    base = 60 + (sum(ord(c) for c in origin + destination) % 80)
    return Decimal(base) if provider == "skyline-air" else (Decimal(base) * Decimal("0.8"))


@dataclass(frozen=True)
class Query:
    category: str
    destination: str
    origin: str | None
    starts_on: date
    ends_on: date
    travelers: int


def _at(day: date, hour: int) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=UTC)


def _offer(
    *,
    id_: str,
    provider: str,
    category: str,
    title: str,
    description: str,
    destination: str,
    starts: datetime,
    ends: datetime,
    travelers: int,
    total: Decimal,
    available: bool,
    now: datetime,
    origin: str | None = None,
) -> dict[str, Any]:
    offer: dict[str, Any] = {
        "id": id_,
        "providerId": provider,
        "category": category,
        "title": title,
        "description": description,
        "destination": destination,
        "startsAt": starts.isoformat(),
        "endsAt": ends.isoformat(),
        "travelers": travelers,
        "price": _money(total),
        "revision": "r1",
        "available": available,
        "validUntil": (now + VALIDITY).isoformat(),
        "restrictions": _RESTRICTIONS[provider],
    }
    if origin:
        offer["origin"] = origin
    return offer


def _days(q: Query) -> list[date]:
    return [q.starts_on + timedelta(days=i) for i in range((q.ends_on - q.starts_on).days + 1)]


def offers_for(provider: str, q: Query, now: datetime) -> list[dict[str, Any]]:
    dest_key = q.destination.strip().lower()
    if dest_key not in DESTINATIONS:
        return []
    dest = DESTINATIONS[dest_key]
    n = q.travelers
    out: list[dict[str, Any]] = []
    if q.category == "transport":
        origin_key = (q.origin or "").strip().lower()
        if origin_key not in ORIGINS or origin_key == dest_key:
            return []
        origin = ORIGINS[origin_key]
        hours = 2 if provider == "skyline-air" else 6
        mode = "flight" if provider == "skyline-air" else "train"
        fare = _fare(provider, origin, dest)
        for d in _days(q):
            starts = _at(d, 8)
            if starts <= now:
                continue
            out.append(
                _offer(
                    id_=f"{provider}.transport.{origin_key}.{dest_key}.{d.isoformat()}.t{n}",
                    provider=provider,
                    category="transport",
                    title=f"{origin} to {dest} ({mode})",
                    description=f"Seat(s) for {n} traveler(s) from {origin} to {dest}.",
                    destination=dest,
                    origin=origin,
                    starts=starts,
                    ends=starts + timedelta(hours=hours),
                    travelers=n,
                    total=fare * n,
                    available=True,
                    now=now,
                )
            )
    elif q.category == "accommodation":
        nights = (q.ends_on - q.starts_on).days
        starts = _at(q.starts_on, 15)
        if nights < 1 or starts <= now:
            return []
        rooms = ceil(n / 2)
        out.append(
            _offer(
                id_=f"{provider}.accommodation.{dest_key}.{q.starts_on.isoformat()}.{q.ends_on.isoformat()}.t{n}",
                provider=provider,
                category="accommodation",
                title=f"{_LODGING_NAME[provider]} {dest}",
                description=f"{nights} night(s), {rooms} room(s) for {n} traveler(s).",
                destination=dest,
                starts=starts,
                ends=_at(q.ends_on, 11),
                travelers=n,
                total=_NIGHTLY[provider] * nights * rooms,
                available=not (provider == "staywell" and dest_key == "barcelona"),
                now=now,
            )
        )
    else:
        for i, (name, hour, per_person) in enumerate(_ACTIVITIES[provider]):
            d = q.starts_on + timedelta(days=i)
            starts = _at(d, hour)
            if d > q.ends_on or starts <= now:
                continue
            out.append(
                _offer(
                    id_=f"{provider}.activity.{dest_key}.{d.isoformat()}.{i}.t{n}",
                    provider=provider,
                    category="activity",
                    title=f"{name} in {dest}",
                    description=f"{name} for {n} traveler(s).",
                    destination=dest,
                    starts=starts,
                    ends=starts + timedelta(hours=3),
                    travelers=n,
                    total=Decimal(per_person) * n,
                    available=True,
                    now=now,
                )
            )
    return out
