"""Read-only MCP tools. Each call acts with the *caller's* bearer token against the backend API."""

import logging
import re
from typing import Any, Literal

import httpx
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from .config import Settings

log = logging.getLogger("travel_mcp")

UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
MAX_OFFERS = 20
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)

# The complete list of backend requests this process may ever make.
ALLOWED_REQUESTS = (
    ("GET", re.compile(r"^/api/trips/[0-9a-fA-F-]{36}$")),
    ("GET", re.compile(r"^/api/trips/[0-9a-fA-F-]{36}/(itinerary|budget|bookings|documents)$")),
    ("POST", re.compile(r"^/api/trips/[0-9a-fA-F-]{36}/search$")),  # provider search, non-mutating
)

ERROR_TEXT = {
    401: "Authentication failed: the access token is missing, expired or invalid.",
    403: "Your role on this trip does not allow this information.",
    404: "Trip not found, or you do not have access to it.",
    422: "The request was not valid.",
    429: "The service is rate limiting requests; try again shortly.",
}


def _field_problems(response: httpx.Response) -> str:
    """Our own validation messages (field + reason only) so the model can correct its request."""
    try:
        errors = response.json()["errors"]
        parts = [
            f"{str(e['field'])[:40]} {str(e['message'])[:120]}"
            for e in errors[:5]
            if isinstance(e, dict) and "field" in e and "message" in e
        ]
    except (ValueError, KeyError, TypeError):
        return ""
    return " Problems: " + "; ".join(parts) + "." if parts else ""


def create_server(settings: Settings | None = None) -> FastMCP:
    cfg = settings or Settings()
    server = FastMCP(
        "travel-planner",
        instructions=(
            "Read-only access to the trips the calling user can see. "
            "Never invent prices, availability or bookings: only report what tools return."
        ),
        host=cfg.mcp_host,
        port=cfg.mcp_port,
        stateless_http=True,
        json_response=True,
    )

    def bearer(ctx: Context[Any, Any, Any]) -> str:
        request = ctx.request_context.request
        header = request.headers.get("authorization", "") if request is not None else ""
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise ToolError(ERROR_TEXT[401])
        return token.strip()

    def trip_path(trip_id: str, suffix: str = "") -> str:
        if not UUID_RE.match(trip_id):
            raise ToolError("trip_id must be a trip identifier (UUID).")
        return f"/api/trips/{trip_id.lower()}{suffix}"

    async def call(
        ctx: Context[Any, Any, Any], method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if not any(method == m and rx.match(path) for m, rx in ALLOWED_REQUESTS):
            raise ToolError("This operation is not available.")  # read-only guard
        token = bearer(ctx)
        try:
            async with httpx.AsyncClient(timeout=cfg.backend_timeout_seconds) as client:
                response = await client.request(
                    method,
                    f"{cfg.backend_url.rstrip('/')}{path}",
                    json=body,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.TimeoutException:
            raise ToolError(
                "The trip service did not answer in time; the data is unavailable."
            ) from None
        except httpx.HTTPError:
            raise ToolError("The trip service is unreachable; the data is unavailable.") from None
        if response.status_code == 200:
            data = response.json()
            return data if isinstance(data, dict) else {"items": data}
        log.warning(
            "backend answered %s for %s %s", response.status_code, method, path.split("/")[-1]
        )
        message = ERROR_TEXT.get(
            response.status_code, "The trip service failed; the data is unavailable."
        )
        if response.status_code == 422:
            message += _field_problems(response)
        raise ToolError(message)

    @server.tool(annotations=READ_ONLY)
    async def get_trip(trip_id: str, ctx: Context[Any, Any, Any]) -> dict[str, Any]:
        """Trip basics: name, destinations, dates, budget, version and the caller's role."""
        return await call(ctx, "GET", trip_path(trip_id))

    @server.tool(annotations=READ_ONLY)
    async def list_itinerary(trip_id: str, ctx: Context[Any, Any, Any]) -> dict[str, Any]:
        """Selected options (with saved quote prices) plus detected issues such as overlaps."""
        return await call(ctx, "GET", trip_path(trip_id, "/itinerary"))

    @server.tool(annotations=READ_ONLY)
    async def get_budget(trip_id: str, ctx: Context[Any, Any, Any]) -> dict[str, Any]:
        """Itemized costs in USD, estimates vs confirmed bookings, totals and remaining budget."""
        return await call(ctx, "GET", trip_path(trip_id, "/budget"))

    @server.tool(annotations=READ_ONLY)
    async def list_bookings(trip_id: str, ctx: Context[Any, Any, Any]) -> dict[str, Any]:
        """Booking outcomes: pending, confirmed, failed or unknown (unresolved)."""
        return await call(ctx, "GET", trip_path(trip_id, "/bookings"))

    @server.tool(annotations=READ_ONLY)
    async def get_document_status(trip_id: str, ctx: Context[Any, Any, Any]) -> dict[str, Any]:
        """Status of generated trip documents (queued, generating, ready, failed)."""
        return await call(ctx, "GET", trip_path(trip_id, "/documents"))

    @server.tool(annotations=READ_ONLY)
    async def search_options(
        trip_id: str,
        category: Literal["transport", "accommodation", "activity"],
        starts_on: str,
        ends_on: str,
        travelers: int,
        ctx: Context[Any, Any, Any],
        destination: str | None = None,
        origin: str | None = None,
    ) -> dict[str, Any]:
        """Search current offers (quotes, not bookings). Prices cover the whole option.

        `origin` is required when category is transport; ask the user for it if unknown.
        """
        if not (DATE_RE.match(starts_on) and DATE_RE.match(ends_on)):
            raise ToolError("Dates must use the format YYYY-MM-DD.")
        if not 1 <= travelers <= 20:
            raise ToolError("travelers must be between 1 and 20.")
        body: dict[str, Any] = {
            "category": category,
            "startsOn": starts_on,
            "endsOn": ends_on,
            "travelers": travelers,
        }
        if destination:
            body["destination"] = destination[:200]
        if origin:
            body["origin"] = origin[:200]
        result = await call(ctx, "POST", trip_path(trip_id, "/search"), body)
        offers = result.get("offers", [])
        if isinstance(offers, list) and len(offers) > MAX_OFFERS:
            result = {**result, "offers": offers[:MAX_OFFERS], "truncated": True}
        return result

    return server
