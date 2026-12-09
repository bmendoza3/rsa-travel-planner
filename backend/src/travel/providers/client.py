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
        self, method: str, path: str, json_body: dict[str, Any] | None = None
    ) -> httpx.Response:
        try:
            return httpx.request(
                method,
                f"{self._base_url}{path}",
                json=json_body,
                headers={"Authorization": f"Bearer {self._token}"},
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
