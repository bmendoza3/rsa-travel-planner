from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, StrictInt, field_validator

from ..deps import Access, require_trip_role
from ..errors import AppError, invalid
from ..providers.client import ProviderClient, ProviderError, ProviderRateLimited
from ..schemas import _parse_date  # noqa: PLC2701

router = APIRouter(prefix="/api/trips")

NOTICE = (
    "These are quotes from suppliers, not bookings. Prices and availability are not guaranteed "
    "until a booking is confirmed."
)


class SearchIn(BaseModel):
    category: Literal["transport", "accommodation", "activity"]
    travelers: StrictInt = Field(ge=1, le=20)
    destination: str | None = Field(default=None, min_length=1, max_length=200)
    origin: str | None = Field(default=None, min_length=1, max_length=200)
    startsOn: str | None = None  # noqa: N815
    endsOn: str | None = None  # noqa: N815
    providerId: str | None = Field(default=None, min_length=1, max_length=128)  # noqa: N815

    @field_validator("startsOn", "endsOn")
    @classmethod
    def _dates(cls, v: str | None) -> str | None:
        if v is not None:
            _parse_date(v)
        return v


@router.post("/{trip_id}/search")
def search(
    body: SearchIn,
    request: Request,
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
) -> dict[str, Any]:
    trip = access.trip
    starts = body.startsOn or trip.starts_on.isoformat()
    ends = body.endsOn or trip.ends_on.isoformat()
    if date.fromisoformat(starts) > date.fromisoformat(ends):
        raise invalid("endsOn", "must be on or after startsOn")
    if body.category == "transport" and not body.origin:
        raise invalid("origin", "is required for transport searches")

    # Data minimization: only search criteria are sent; no user or trip identifiers.
    provider_request: dict[str, Any] = {
        "category": body.category,
        "destination": body.destination or trip.destinations[0],
        "startsOn": starts,
        "endsOn": ends,
        "travelers": body.travelers,
    }
    if body.origin:
        provider_request["origin"] = body.origin
    if body.providerId:
        provider_request["providerId"] = body.providerId

    s = request.app.state.settings
    client = ProviderClient(s.provider_base_url, s.provider_token, s.provider_timeout_seconds)
    try:
        result = client.search(provider_request)
    except ProviderRateLimited as exc:
        raise AppError(429, "RATE_LIMITED", exc.message, {"reason": exc.reason}) from None
    except ProviderError as exc:
        raise AppError(
            503, "SEARCH_FAILED", "The search could not be completed.", {"reason": exc.reason}
        ) from None

    offers = [
        {
            **o.model_dump(exclude_none=True),
            "priceType": "quote",
            "guaranteed": False,
        }
        for o in result.offers
    ]
    status = "partial" if result.partial else ("complete" if offers else "empty")
    return {
        "status": status,
        "offers": offers,
        "warnings": [w.model_dump() for w in result.warnings],
        "searchedAt": result.searchedAt,
        "retrievedAt": datetime.now(UTC).isoformat(),
        "freshness": {"expiresAt": min((o["validUntil"] for o in offers), default=None)},
        "notice": NOTICE,
    }
