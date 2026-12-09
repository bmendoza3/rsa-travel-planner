"""Deterministic fixture catalog. All data is derived from the controllable clock.

Documented simplifications: dates/times are UTC (no timezone arithmetic); three destinations,
four origins, two suppliers per category.
"""

import hashlib
import json
import re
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
QUOTE_WINDOW_MINUTES = (
    30  # a quote deadline stays fixed within a window (contract: revision follows it)
)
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
        "revision": "pending",
        "available": available,
        "validUntil": quote_deadline(now).isoformat(),
        "restrictions": _RESTRICTIONS[provider],
    }
    if origin:
        offer["origin"] = origin
    offer["revision"] = revision_of(offer)
    return offer


def _days(q: Query) -> list[date]:
    return [q.starts_on + timedelta(days=i) for i in range((q.ends_on - q.starts_on).days + 1)]


def offers_for(
    provider: str, q: Query, now: datetime, include_started: bool = False
) -> list[dict[str, Any]]:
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
            started = starts <= now
            if started and not include_started:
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
                    available=not started,
                    now=now,
                )
            )
    elif q.category == "accommodation":
        nights = (q.ends_on - q.starts_on).days
        starts = _at(q.starts_on, 15)
        started = starts <= now
        if nights < 1 or (started and not include_started):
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
                available=not started and not (provider == "staywell" and dest_key == "barcelona"),
                now=now,
            )
        )
    else:
        for i, (name, hour, per_person) in enumerate(_ACTIVITIES[provider]):
            d = q.starts_on + timedelta(days=i)
            starts = _at(d, hour)
            started = starts <= now
            if d > q.ends_on or (started and not include_started):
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
                    available=not started,
                    now=now,
                )
            )
    return out


def quote_deadline(now: datetime) -> datetime:
    """Deadline shared by every quote issued in the same half-hour window.

    A sliding `now + 1h` made every lookup a different quote (new revision each call), so a booking
    made seconds after a review was rejected as OFFER_CHANGED. Issued quotes stay valid 30-60 min.
    """
    start = now.replace(
        minute=now.minute - now.minute % QUOTE_WINDOW_MINUTES, second=0, microsecond=0
    )
    return start + VALIDITY


def revision_of(offer: dict[str, Any]) -> str:
    """Short hash of the quote terms (price, availability, schedule, party, validity)."""
    canon = json.dumps(
        [
            offer["price"]["amount"],
            offer["available"],
            offer["startsAt"],
            offer["endsAt"],
            offer["travelers"],
            offer["validUntil"],
        ]
    )
    return "r-" + hashlib.sha256(canon.encode()).hexdigest()[:10]


def apply_override(offer: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    if not override:
        return offer
    out = {**offer, "price": dict(offer["price"])}
    if "price" in override:
        out["price"]["amount"] = override["price"]
    if "available" in override:
        out["available"] = override["available"]
    out["revision"] = revision_of(out)
    return out


_SAFE_ID = re.compile(r"^[a-z0-9.\-]{1,128}$")


def _parse_day(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None
    except ValueError:
        return None


def offer_by_id(offer_id: str, now: datetime) -> dict[str, Any] | None:
    """Rebuild an offer from its self-describing id (allowlist parsing, no I/O)."""
    if not _SAFE_ID.match(offer_id):
        return None
    parts = offer_id.split(".")
    if len(parts) != 6 or parts[0] not in SUPPLIERS or SUPPLIERS[parts[0]] != parts[1]:
        return None
    provider, category, tail = parts[0], parts[1], parts[2:]
    if not re.fullmatch(r"t\d{1,2}", tail[-1]) or not 1 <= int(tail[-1][1:]) <= 20:
        return None
    n = int(tail[-1][1:])
    if category == "transport":
        origin, dest, day = tail[0], tail[1], _parse_day(tail[2])
        if day is None:
            return None
        q = Query(category, dest, origin, day, day, n)
    elif category == "accommodation":
        dest, start, end = tail[0], _parse_day(tail[1]), _parse_day(tail[2])
        if start is None or end is None:
            return None
        q = Query(category, dest, None, start, end, n)
    else:
        dest, day = tail[0], _parse_day(tail[1])
        if day is None or not tail[2].isdigit() or int(tail[2]) >= len(_ACTIVITIES[provider]):
            return None
        q = Query(category, dest, None, day - timedelta(days=int(tail[2])), day, n)
    return next(
        (o for o in offers_for(provider, q, now, include_started=True) if o["id"] == offer_id), None
    )
