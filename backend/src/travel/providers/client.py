"""The only module that speaks HTTP to the travel provider (public contract only)."""

import logging
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger("travel.provider")

_AMOUNT = re.compile(r"^(0|[1-9][0-9]*)\.[0-9]{2}$")


class ProviderError(Exception):
    """A search could not be completed. `reason` is a stable, user-safe code."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


class ProviderRateLimited(ProviderError):
    def __init__(self) -> None:
        super().__init__("RATE_LIMITED", "The provider is rate limiting requests.")


class Money(BaseModel):
    model_config = ConfigDict(extra="ignore")
    amount: str = Field(pattern=_AMOUNT.pattern)
    currency: Literal["USD"]


class Offer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=128)
    providerId: str = Field(min_length=1, max_length=128)  # noqa: N815
    category: Literal["transport", "accommodation", "activity"]
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    destination: str = Field(min_length=1)
    origin: str | None = None
    startsAt: str  # noqa: N815
    endsAt: str  # noqa: N815
    travelers: int = Field(ge=1, le=20)
    price: Money
    revision: str = Field(min_length=1)
    available: bool
    validUntil: str  # noqa: N815
    restrictions: list[str] = Field(default_factory=list)


class ProviderBooking(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=128)
    clientReference: str = Field(min_length=1, max_length=128)  # noqa: N815
    offer: Offer
    status: Literal["pending", "confirmed", "failed"]
    createdAt: str  # noqa: N815
    updatedAt: str  # noqa: N815
    failure: dict[str, str] | None = None


class ProviderRejected(Exception):
    """The provider definitively refused the request: nothing was created."""

    def __init__(self, status: int, code: str):
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code


class Warning_(BaseModel):  # noqa: N801
    model_config = ConfigDict(extra="ignore")
    providerId: str = Field(min_length=1)  # noqa: N815
    code: Literal["PROVIDER_UNAVAILABLE", "PROVIDER_TIMEOUT", "RATE_LIMITED"]
    message: str = Field(min_length=1)


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    offers: list[Offer]
    partial: bool
    warnings: list[Warning_]
    searchedAt: str  # noqa: N815


class ProviderClient:
    def __init__(self, base_url: str, token: str, timeout_seconds: float):
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout_seconds

    def _request(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            return httpx.request(
                method,
                f"{self._base_url}{path}",
                json=json_body,
                headers={"Authorization": f"Bearer {self._token}", **(extra_headers or {})},
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise ProviderError(
                "PROVIDER_TIMEOUT", "The provider did not answer in time."
            ) from None
        except httpx.HTTPError:
            raise ProviderError("PROVIDER_UNAVAILABLE", "The provider is unreachable.") from None

    @staticmethod
    def _check_status(status: int) -> None:
        if status == 429:
            raise ProviderRateLimited()
        if status in (401, 403):
            log.error("provider rejected service credentials (status %s)", status)
            raise ProviderError("PROVIDER_AUTH", "The provider rejected our credentials.")
        if status == 503:
            raise ProviderError("PROVIDER_UNAVAILABLE", "The provider is unavailable.")

    @staticmethod
    def _bad_response() -> ProviderError:
        log.error("provider response violated the contract")
        return ProviderError("PROVIDER_BAD_RESPONSE", "The provider returned an unexpected answer.")

    def search(self, request: dict[str, Any]) -> SearchResponse:
        response = self._request("POST", "/offers/search", request)
        self._check_status(response.status_code)
        if response.status_code != 200:
            raise self._bad_response()
        try:
            return SearchResponse.model_validate_json(response.content)
        except ValidationError:
            raise self._bad_response() from None

    def get_offer(self, offer_id: str) -> Offer | None:
        """Current quote for an offer, or None if the provider does not know it.

        `offer_id` must already match the allowlist (it is placed in the URL path).
        """
        response = self._request("GET", f"/offers/{offer_id}")
        if response.status_code == 404:
            return None
        self._check_status(response.status_code)
        if response.status_code != 200:
            raise self._bad_response()
        try:
            return Offer.model_validate_json(response.content)
        except ValidationError:
            raise self._bad_response() from None

    def create_booking(
        self, key: str, reference: str, offer_id: str, revision: str, price: dict[str, str]
    ) -> ProviderBooking:
        """Create (or idempotently replay) a booking.

        Raises ProviderRejected when nothing was created (definitive) and ProviderError when the
        outcome is indefinite (timeout, unreachable, 503, malformed answer): the caller must
        treat that as unknown, never as failed.
        """
        response = self._request(
            "POST",
            "/bookings",
            {
                "clientReference": reference,
                "offerId": offer_id,
                "expectedOfferRevision": revision,
                "expectedPrice": price,
            },
            {"Idempotency-Key": key},
        )
        status = response.status_code
        if status in (200, 201):
            try:
                return ProviderBooking.model_validate_json(response.content)
            except ValidationError:
                raise self._bad_response() from None
        if status in (400, 401, 403, 404, 409, 429):
            raise ProviderRejected(status, self._error_code(response, status))
        if status == 503:
            raise ProviderError("PROVIDER_UNAVAILABLE", "The provider is unavailable.")
        raise self._bad_response()

    def get_booking_by_reference(self, reference: str) -> ProviderBooking | None:
        """Current provider state for our reference; None when no booking is visible."""
        response = self._request("GET", f"/bookings/by-reference/{reference}")
        if response.status_code == 404:
            return None
        self._check_status(response.status_code)
        if response.status_code != 200:
            raise self._bad_response()
        try:
            return ProviderBooking.model_validate_json(response.content)
        except ValidationError:
            raise self._bad_response() from None

    @staticmethod
    def _error_code(response: httpx.Response, status: int) -> str:
        try:
            code = response.json().get("code")
        except ValueError:
            code = None
        known = {"OFFER_CHANGED", "OFFER_UNAVAILABLE", "IDEMPOTENCY_CONFLICT", "REFERENCE_CONFLICT"}
        if status == 409:
            return code if code in known else "CONFLICT"
        return {
            400: "BAD_REQUEST",
            401: "UNAUTHORIZED",
            403: "UNAUTHORIZED",
            404: "NOT_FOUND",
            429: "RATE_LIMITED",
        }[status]
