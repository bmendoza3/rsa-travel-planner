import asyncio
import json
import re
import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .bookings import DEFAULT_FAILURE, BookingStore, Conflict, Replay, body_hash, caller_of
from .fixtures import (
    MAX_WINDOW_DAYS,
    SUPPLIERS,
    Query,
    apply_override,
    offer_by_id,
    offers_for,
)

MAX_BODY_BYTES = 64 * 1024
MAX_DELAY_MS = 10_000
FAIL_CODES = {
    "unavailable": "PROVIDER_UNAVAILABLE",
    "timeout": "PROVIDER_TIMEOUT",
    "rate_limited": "RATE_LIMITED",
}
_AMOUNT = re.compile(r"^(0|[1-9][0-9]*)\.[0-9]{2}$")


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    category: Literal["transport", "accommodation", "activity"]
    destination: str = Field(min_length=1, max_length=200)
    origin: str | None = Field(default=None, min_length=1, max_length=200)
    startsOn: date  # noqa: N815
    endsOn: date  # noqa: N815
    travelers: StrictInt = Field(ge=1, le=20)
    providerId: str | None = Field(default=None, min_length=1, max_length=128)  # noqa: N815


class MoneyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: str = Field(pattern=_AMOUNT.pattern)
    currency: Literal["USD"]


class BookingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clientReference: str = Field(min_length=1, max_length=128)  # noqa: N815
    offerId: str = Field(min_length=1, max_length=128)  # noqa: N815
    expectedOfferRevision: str = Field(min_length=1, max_length=256)  # noqa: N815
    expectedPrice: MoneyIn  # noqa: N815


class BookingControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    behavior: Literal["ok", "lose_response", "unavailable", "rate_limited"] | None = None
    outcome: Literal["confirmed", "pending", "failed"] | None = None
    delayMs: StrictInt = Field(default=0, ge=0, le=MAX_DELAY_MS)  # noqa: N815
    providerId: str | None = Field(default=None, max_length=128)  # noqa: N815


class ReadsControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    behavior: Literal["ok", "unavailable", "rate_limited"]


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["confirmed", "failed"]
    bookingId: str | None = Field(default=None, max_length=128)  # noqa: N815
    failure: dict[str, str] | None = None


class ControlRequest(BaseModel):
    mode: Literal["ok", "unavailable", "timeout", "rate_limited", "slow"]
    delayMs: StrictInt = Field(default=0, ge=0, le=MAX_DELAY_MS)  # noqa: N815


def _error(status: int, code: str, message: str) -> JSONResponse:
    rid = uuid.uuid4().hex
    return JSONResponse(
        {"code": code, "message": message, "requestId": rid},
        status_code=status,
        headers={"X-Request-Id": rid},
    )


def _has_null(raw: bytes) -> bool:
    """The contract's optional fields are not nullable: an explicit null is a schema violation."""
    try:
        data = json.loads(raw)
    except ValueError:
        return False  # malformed JSON is reported by model validation
    return isinstance(data, dict) and any(v is None for v in data.values())


# Public demo value taken from the supplied contract; not a secret.
DEMO_TOKEN_PREFIX = "travel-demo-token"  # noqa: S105  # nosec B105


def _bearer(request: Request) -> str | None:
    parts = request.headers.get("authorization", "").split()
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].startswith(DEMO_TOKEN_PREFIX):
        return parts[1]
    return None


def _authorized(request: Request) -> bool:
    """Demo auth: bearer must start with the demo prefix; the full token identifies the caller."""
    parts = request.headers.get("authorization", "").split()
    return (
        len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].startswith(DEMO_TOKEN_PREFIX)
    )


async def _read_json_body(request: Request) -> bytes | JSONResponse:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        return _error(400, "BAD_REQUEST", "Request body too large.")
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return _error(400, "BAD_REQUEST", "Request body too large.")
    return raw


def create_app(
    now: datetime | None = None, control_enabled: bool = False, db_path: str = ":memory:"
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    initial_now = now
    modes: dict[str, ControlRequest] = {}
    overrides: dict[str, dict[str, Any]] = {}
    clock_state: dict[str, datetime | None] = {"now": now}
    store = BookingStore(db_path)
    booking_cfg: dict[str, Any] = {
        "behavior": "ok",
        "delayMs": 0,
        "outcome": "confirmed",
        "per": {},
    }
    reads_cfg = {"behavior": "ok"}

    def clock() -> datetime:
        fixed = clock_state["now"]
        return fixed if fixed is not None else datetime.now(UTC)

    @app.exception_handler(StarletteHTTPException)
    async def _http_exc(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        resp = _error(
            exc.status_code,
            "NOT_FOUND" if exc.status_code == 404 else "BAD_REQUEST",
            "Not found." if exc.status_code == 404 else "Method not allowed.",
        )
        for name, value in (exc.headers or {}).items():
            resp.headers[name] = value
        return resp

    @app.post("/v1/offers/search")
    async def search(request: Request) -> Response:
        if not _authorized(request):
            return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
        raw = await _read_json_body(request)
        if isinstance(raw, JSONResponse):
            return raw
        if _has_null(raw):
            return _error(400, "BAD_REQUEST", "null is not allowed.")
        try:
            req = SearchRequest.model_validate_json(raw, strict=True)
        except ValidationError:
            return _error(400, "BAD_REQUEST", "Invalid search request.")
        if req.startsOn > req.endsOn:
            return _error(400, "BAD_REQUEST", "startsOn must be on or before endsOn.")
        if (req.endsOn - req.startsOn).days >= MAX_WINDOW_DAYS:
            return _error(400, "BAD_REQUEST", f"Date window may not exceed {MAX_WINDOW_DAYS} days.")
        if req.category == "transport" and not req.origin:
            return _error(400, "BAD_REQUEST", "origin is required for transport.")
        if req.providerId is not None and SUPPLIERS.get(req.providerId) != req.category:
            return _error(400, "BAD_REQUEST", "Unknown supplier for this category.")

        queried = (
            [req.providerId]
            if req.providerId
            else [p for p, c in SUPPLIERS.items() if c == req.category]
        )
        query = Query(
            req.category, req.destination, req.origin, req.startsOn, req.endsOn, req.travelers
        )
        current = clock()
        offers: list[dict[str, Any]] = []
        warnings: list[dict[str, str]] = []
        delay = 0
        for provider in queried:
            ctl = modes.get(provider)
            if ctl is not None and ctl.mode in FAIL_CODES:
                warnings.append(
                    {
                        "providerId": provider,
                        "code": FAIL_CODES[ctl.mode],
                        "message": f"Supplier {provider} failed: {ctl.mode}.",
                    }
                )
                continue
            if ctl is not None and ctl.mode == "slow":
                delay = max(delay, ctl.delayMs)
            offers.extend(
                apply_override(o, overrides.get(o["id"]))
                for o in offers_for(provider, query, current)
            )
        if delay:
            await asyncio.sleep(delay / 1000)
        if len(warnings) == len(queried):
            if len(queried) == 1 and warnings[0]["code"] == "RATE_LIMITED":
                return _error(429, "RATE_LIMITED", "Supplier rate limited.")
            return _error(503, "PROVIDER_UNAVAILABLE", "No supplier could be searched.")
        return JSONResponse(
            {
                "offers": offers,
                "partial": bool(warnings),
                "warnings": warnings,
                "searchedAt": current.isoformat(),
            }
        )

    @app.get("/v1/offers/{offer_id}")
    async def get_offer(offer_id: str, request: Request) -> Response:
        if not _authorized(request):
            return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
        offer = offer_by_id(offer_id, clock())
        if offer is None:
            return _error(404, "NOT_FOUND", "Offer not found.")
        return JSONResponse(apply_override(offer, overrides.get(offer_id)))

    def _outage(behavior: str) -> Response | None:
        if behavior == "unavailable":
            return _error(503, "PROVIDER_UNAVAILABLE", "Provider temporarily unavailable.")
        if behavior == "rate_limited":
            return _error(429, "RATE_LIMITED", "Rate limit reached.")
        return None

    @app.post("/v1/bookings")
    async def create_booking(request: Request) -> Response:
        token = _bearer(request)
        if token is None:
            return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
        key = request.headers.get("idempotency-key", "")
        if not 1 <= len(key) <= 128:
            return _error(400, "BAD_REQUEST", "Idempotency-Key header is required (1-128 chars).")
        raw = await _read_json_body(request)
        if isinstance(raw, JSONResponse):
            return raw
        if _has_null(raw):
            return _error(400, "BAD_REQUEST", "null is not allowed.")
        try:
            req = BookingRequest.model_validate_json(raw, strict=True)
        except ValidationError:
            return _error(400, "BAD_REQUEST", "Invalid booking request.")
        if (down := _outage(booking_cfg["behavior"])) is not None:
            return down
        caller = caller_of(token)
        digest = body_hash(req.model_dump())
        current = clock()
        with store.lock:  # one critical section: check, validate and insert are atomic
            prior = store.prior(caller, key, digest, req.clientReference)
            if isinstance(prior, Replay):
                return JSONResponse(prior.booking, status_code=200)
            if isinstance(prior, Conflict):
                return _error(409, prior.code, "Booking not created.")
            base = offer_by_id(req.offerId, current)
            if base is None:
                return _error(404, "NOT_FOUND", "Offer not found.")
            offer = apply_override(base, overrides.get(req.offerId))
            if not offer["available"]:
                return _error(409, "OFFER_UNAVAILABLE", "The offer is no longer available.")
            if (
                offer["revision"] != req.expectedOfferRevision
                or offer["price"] != req.expectedPrice.model_dump()
            ):
                return _error(409, "OFFER_CHANGED", "The offer changed since it was reviewed.")
            outcome = booking_cfg["per"].get(offer["providerId"], booking_cfg["outcome"])
            created = store.create(
                caller,
                key,
                digest,
                req.clientReference,
                offer,
                outcome,
                DEFAULT_FAILURE if outcome == "failed" else None,
                current.isoformat(),
            )
        if booking_cfg["behavior"] == "lose_response":
            await asyncio.sleep(booking_cfg["delayMs"] / 1000)
        return JSONResponse(created, status_code=201)

    async def _lookup(request: Request, fetch: Any) -> Response:
        token = _bearer(request)
        if token is None:
            return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
        if (down := _outage(reads_cfg["behavior"])) is not None:
            return down
        found = fetch(caller_of(token))
        if found is None:
            return _error(404, "NOT_FOUND", "Booking not found.")
        return JSONResponse(found)

    @app.get("/v1/bookings/by-reference/{client_reference}")
    async def booking_by_reference(client_reference: str, request: Request) -> Response:
        return await _lookup(request, lambda c: store.get_by_reference(c, client_reference))

    @app.get("/v1/bookings/{booking_id}")
    async def booking_by_id(booking_id: str, request: Request) -> Response:
        return await _lookup(request, lambda c: store.get(c, booking_id))

    if control_enabled:

        async def _control_body(request: Request, model: Any) -> Any:
            if not _authorized(request):
                return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
            raw = await _read_json_body(request)
            if isinstance(raw, JSONResponse):
                return raw
            try:
                return model.model_validate_json(raw, strict=True)
            except ValidationError:
                return _error(400, "BAD_REQUEST", "Invalid control request.")

        @app.put("/_control/bookings")
        async def set_booking_mode(request: Request) -> Response:
            ctl = await _control_body(request, BookingControl)
            if isinstance(ctl, Response):
                return ctl
            if ctl.behavior is None and ctl.outcome is None:
                return _error(400, "BAD_REQUEST", "Provide behavior and/or outcome.")
            if ctl.providerId is not None and (
                ctl.outcome is None or ctl.providerId not in SUPPLIERS
            ):
                return _error(
                    400, "BAD_REQUEST", "providerId needs a known supplier and an outcome."
                )
            if ctl.behavior is not None:
                booking_cfg["behavior"], booking_cfg["delayMs"] = ctl.behavior, ctl.delayMs
            if ctl.outcome is not None:
                if ctl.providerId:
                    booking_cfg["per"][ctl.providerId] = ctl.outcome
                else:
                    booking_cfg["outcome"] = ctl.outcome
            return Response(status_code=204)

        @app.put("/_control/reads")
        async def set_reads_mode(request: Request) -> Response:
            ctl = await _control_body(request, ReadsControl)
            if isinstance(ctl, Response):
                return ctl
            reads_cfg["behavior"] = ctl.behavior
            return Response(status_code=204)

        @app.post("/_control/bookings/resolve")
        async def resolve_bookings(request: Request) -> Response:
            ctl = await _control_body(request, ResolveRequest)
            if isinstance(ctl, Response):
                return ctl
            failure = (ctl.failure or DEFAULT_FAILURE) if ctl.outcome == "failed" else None
            result = store.resolve(ctl.outcome, failure, clock().isoformat(), ctl.bookingId)
            if result == "not_found":
                return _error(404, "NOT_FOUND", "Booking not found.")
            if result == "terminal":
                return _error(409, "CONFLICT", "Booking is already in a terminal state.")
            return Response(status_code=204)

        @app.put("/_control/suppliers/{provider_id}")
        async def set_mode(provider_id: str, request: Request) -> Response:
            if not _authorized(request):
                return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
            raw = await _read_json_body(request)
            if isinstance(raw, JSONResponse):
                return raw
            try:
                ctl = ControlRequest.model_validate_json(raw, strict=True)
            except ValidationError:
                return _error(400, "BAD_REQUEST", "Invalid control request.")
            if provider_id not in SUPPLIERS:
                return _error(400, "BAD_REQUEST", "Unknown supplier.")
            modes[provider_id] = ctl
            return Response(status_code=204)

        @app.put("/_control/offers/{offer_id}")
        async def set_override(offer_id: str, request: Request) -> Response:
            if not _authorized(request):
                return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
            raw = await _read_json_body(request)
            if isinstance(raw, JSONResponse):
                return raw
            try:
                data = json.loads(raw)
            except ValueError:
                return _error(400, "BAD_REQUEST", "Invalid JSON.")
            price, available = (
                data.get("price") if isinstance(data, dict) else None,
                data.get("available") if isinstance(data, dict) else None,
            )
            valid = (
                isinstance(data, dict)
                and (price is not None or available is not None)
                and set(data) <= {"price", "available"}
                and (price is None or (isinstance(price, str) and _AMOUNT.match(price)))
                and (available is None or isinstance(available, bool))
            )
            if not valid:
                return _error(400, "BAD_REQUEST", "Provide price (e.g. 120.00) and/or available.")
            if offer_by_id(offer_id, clock()) is None:
                return _error(404, "NOT_FOUND", "Offer not found.")
            overrides[offer_id] = {
                k: v for k, v in (("price", price), ("available", available)) if v is not None
            }
            return Response(status_code=204)

        @app.post("/_control/clock")
        async def set_clock(request: Request) -> Response:
            if not _authorized(request):
                return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
            raw = await _read_json_body(request)
            if isinstance(raw, JSONResponse):
                return raw
            try:
                value = datetime.fromisoformat(json.loads(raw)["now"])
            except (ValueError, KeyError, TypeError):
                return _error(
                    400, "BAD_REQUEST", "Provide now as an ISO-8601 datetime with offset."
                )
            if value.tzinfo is None:
                return _error(400, "BAD_REQUEST", "now must include a UTC offset.")
            clock_state["now"] = value
            return Response(status_code=204)

        @app.post("/_control/reset")
        async def reset(request: Request) -> Response:
            if not _authorized(request):
                return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
            modes.clear()
            overrides.clear()
            store.reset()
            booking_cfg.update(behavior="ok", delayMs=0, outcome="confirmed", per={})
            reads_cfg["behavior"] = "ok"
            clock_state["now"] = initial_now
            return Response(status_code=204)

    return app
