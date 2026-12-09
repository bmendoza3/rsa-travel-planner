import asyncio
import json
import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .fixtures import MAX_WINDOW_DAYS, SUPPLIERS, Query, offers_for

MAX_BODY_BYTES = 64 * 1024
MAX_DELAY_MS = 10_000
FAIL_CODES = {
    "unavailable": "PROVIDER_UNAVAILABLE",
    "timeout": "PROVIDER_TIMEOUT",
    "rate_limited": "RATE_LIMITED",
}


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: Literal["transport", "accommodation", "activity"]
    destination: str = Field(min_length=1, max_length=200)
    origin: str | None = Field(default=None, min_length=1, max_length=200)
    startsOn: date
    endsOn: date
    travelers: StrictInt = Field(ge=1, le=20)
    providerId: str | None = Field(default=None, min_length=1, max_length=128)


class ControlRequest(BaseModel):
    mode: Literal["ok", "unavailable", "timeout", "rate_limited", "slow"]
    delayMs: StrictInt = Field(default=0, ge=0, le=MAX_DELAY_MS)


def _error(status: int, code: str, message: str) -> JSONResponse:
    rid = uuid.uuid4().hex
    return JSONResponse(
        {"code": code, "message": message, "requestId": rid},
        status_code=status,
        headers={"X-Request-Id": rid},
    )


# Public demo value taken from the supplied contract; not a secret.
DEMO_TOKEN_PREFIX = "travel-demo-token"  # noqa: S105  # nosec B105


def _has_null(raw: bytes) -> bool:
    """The contract's optional fields are not nullable: an explicit null is a schema violation."""
    try:
        data = json.loads(raw)
    except ValueError:
        return False  # malformed JSON is reported by model validation
    return isinstance(data, dict) and any(v is None for v in data.values())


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


def create_app(now: datetime | None = None, control_enabled: bool = False) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    modes: dict[str, ControlRequest] = {}

    def clock() -> datetime:
        return now if now is not None else datetime.now(UTC)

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
            offers.extend(offers_for(provider, query, current))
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

    if control_enabled:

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

        @app.post("/_control/reset")
        async def reset(request: Request) -> Response:
            if not _authorized(request):
                return _error(401, "UNAUTHORIZED", "Missing or invalid bearer token.")
            modes.clear()
            return Response(status_code=204)

    return app
