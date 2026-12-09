"""Pure itinerary rules (no I/O): issue detection and explanatory notes."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

NOTES = [
    "Times are compared in UTC; local time zones are not modeled.",
    "Schedule conflicts only consider overlapping times; "
    "travel time between places is not modeled.",
    "Accommodation may overlap other items by design; "
    "only accommodation-vs-accommodation overlaps are flagged.",
    "Prices are quotes captured when each option was added, "
    "not guaranteed until a booking is confirmed.",
]


@dataclass(frozen=True)
class ItemView:
    id: str
    position: int
    category: str
    starts_at: datetime
    ends_at: datetime
    valid_until: datetime


def _overlap(a: ItemView, b: ItemView) -> bool:
    return a.starts_at < b.ends_at and b.starts_at < a.ends_at


def _pairs(items: Sequence[ItemView]) -> set[str]:
    ids: set[str] = set()
    for i, a in enumerate(items):
        for b in items[i + 1 :]:
            if _overlap(a, b):
                ids.update((a.id, b.id))
    return ids


def detect_issues(
    items: Sequence[ItemView], trip_starts: date, trip_ends: date, now: datetime
) -> list[dict[str, object]]:
    ordered = sorted(items, key=lambda i: i.position)

    def issue(code: str, severity: str, message: str, ids: set[str]) -> dict[str, object]:
        return {
            "code": code,
            "severity": severity,
            "message": message,
            "itemIds": [i.id for i in ordered if i.id in ids],
        }

    found: list[dict[str, object]] = []
    expired = {i.id for i in ordered if i.valid_until <= now}
    if expired:
        found.append(
            issue(
                "EXPIRED_PRICE",
                "error",
                "These prices are no longer valid; they will be re-checked before booking.",
                expired,
            )
        )
    others = [i for i in ordered if i.category != "accommodation"]
    if overlapping := _pairs(others):
        found.append(
            issue("SCHEDULE_OVERLAP", "warning", "These items overlap in time.", overlapping)
        )
    stays = [i for i in ordered if i.category == "accommodation"]
    if overlapping := _pairs(stays):
        found.append(issue("ACCOMMODATION_OVERLAP", "warning", "These stays overlap.", overlapping))
    outside = {
        i.id for i in ordered if i.starts_at.date() < trip_starts or i.ends_at.date() > trip_ends
    }
    if outside:
        found.append(
            issue(
                "OUTSIDE_TRIP_DATES", "warning", "These items fall outside the trip dates.", outside
            )
        )
    if not any(i.category == "transport" for i in ordered):
        found.append(
            issue("MISSING_TRANSPORT", "info", "No transportation has been added yet.", set())
        )
    if not stays:
        found.append(
            issue("MISSING_ACCOMMODATION", "info", "No accommodation has been added yet.", set())
        )
    return found
