"""US-12 — read-only MCP server (spec US-12)."""

import asyncio
import re

import pytest

TRIP = "0190b0f0-1111-7222-8333-444455556666"
TOOLS = {
    "get_trip",
    "list_itinerary",
    "get_budget",
    "list_bookings",
    "get_document_status",
    "search_options",
}


def text_of(result) -> str:
    return " ".join(getattr(c, "text", "") for c in result.content)


async def test_b1_exactly_the_read_only_tools_are_exposed(session_for):
    async with session_for("tok") as s:
        tools = (await s.list_tools()).tools
    assert {t.name for t in tools} == TOOLS
    assert all(t.annotations and t.annotations.readOnlyHint for t in tools)
    assert not [
        t.name
        for t in tools
        if re.match(
            r"(book|add|create|delete|update|remove|reorder|pay|cancel|checkout|retry|refresh|set|put)",
            t.name,
        )
    ]


@pytest.mark.parametrize(
    ("tool", "args", "method", "path"),
    [
        ("get_trip", {}, "GET", f"/api/trips/{TRIP}"),
        ("list_itinerary", {}, "GET", f"/api/trips/{TRIP}/itinerary"),
        ("get_budget", {}, "GET", f"/api/trips/{TRIP}/budget"),
        ("list_bookings", {}, "GET", f"/api/trips/{TRIP}/bookings"),
        ("get_document_status", {}, "GET", f"/api/trips/{TRIP}/documents"),
        (
            "search_options",
            {
                "category": "accommodation",
                "starts_on": "2031-02-10",
                "ends_on": "2031-02-12",
                "travelers": 2,
            },
            "POST",
            f"/api/trips/{TRIP}/search",
        ),
    ],
)
async def test_b2_b3_each_tool_makes_one_allowed_request_with_the_callers_token(
    session_for, backend, tool, args, method, path
):
    async with session_for("alice-token") as s:
        result = await s.call_tool(tool, {"trip_id": TRIP, **args})
    assert not result.isError, text_of(result)
    assert backend.requests == [
        {
            "method": method,
            "path": path,
            "auth": "Bearer alice-token",
            "body": backend.requests[0]["body"],
        }
    ]


async def test_b3_search_sends_only_validated_fields(session_for, backend):
    async with session_for("t") as s:
        await s.call_tool(
            "search_options",
            {
                "trip_id": TRIP,
                "category": "activity",
                "starts_on": "2031-02-10",
                "ends_on": "2031-02-10",
                "travelers": 3,
                "destination": "Lisbon",
            },
        )
    assert backend.requests[0]["body"] == {
        "category": "activity",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-10",
        "travelers": 3,
        "destination": "Lisbon",
    }


async def test_b3_missing_token_is_an_error_and_reaches_no_backend(session_for, backend):
    async with session_for(None) as s:
        result = await s.call_tool("get_trip", {"trip_id": TRIP})
    assert result.isError and "authentication" in text_of(result).lower()
    assert backend.requests == []


async def test_b3_concurrent_callers_never_share_tokens(session_for, backend):
    async def call(token):
        async with session_for(token) as s:
            await s.call_tool("get_trip", {"trip_id": TRIP})

    await asyncio.gather(*[call(f"user-{i}") for i in range(6)])
    assert sorted(r["auth"] for r in backend.requests) == sorted(
        f"Bearer user-{i}" for i in range(6)
    )


@pytest.mark.parametrize(
    "bad", ["../../admin", f"{TRIP}/../x", "not-a-uuid", f"{TRIP}?x=1", "", "a" * 500]
)
async def test_b5_hostile_trip_ids_never_reach_the_backend(session_for, backend, bad):
    async with session_for("t") as s:
        result = await s.call_tool("get_trip", {"trip_id": bad})
    assert result.isError and backend.requests == []


@pytest.mark.parametrize(
    "args",
    [
        {
            "category": "accommodation",
            "starts_on": "tomorrow",
            "ends_on": "2031-02-12",
            "travelers": 2,
        },
        {
            "category": "accommodation",
            "starts_on": "2031-02-10",
            "ends_on": "2031-02-12",
            "travelers": 0,
        },
        {
            "category": "accommodation",
            "starts_on": "2031-02-10",
            "ends_on": "2031-02-12",
            "travelers": 21,
        },
        {"category": "flights", "starts_on": "2031-02-10", "ends_on": "2031-02-12", "travelers": 2},
    ],
)
async def test_b5_search_arguments_are_validated(session_for, backend, args):
    async with session_for("t") as s:
        result = await s.call_tool("search_options", {"trip_id": TRIP, **args})
    assert result.isError and backend.requests == []


@pytest.mark.parametrize(
    ("status", "fragment"),
    [
        (401, "authentication"),
        (403, "role"),
        (404, "not found"),
        (429, "rate"),
        (500, "unavailable"),
        (503, "unavailable"),
    ],
)
async def test_b4_b7_backend_errors_become_safe_tool_errors(session_for, backend, status, fragment):
    backend.status, backend.body = (
        status,
        {"code": "SECRET_INTERNAL", "message": "stack trace /srv/app.py"},
    )
    async with session_for("t") as s:
        result = await s.call_tool("get_trip", {"trip_id": TRIP})
    assert result.isError and fragment in text_of(result).lower()
    assert "SECRET_INTERNAL" not in text_of(result) and "/srv" not in text_of(result)


async def test_b7_backend_timeout_is_an_error_not_an_empty_result(session_for, backend):
    backend.delay = 2.0  # server timeout is 1s
    async with session_for("t") as s:
        result = await s.call_tool("get_budget", {"trip_id": TRIP})
    assert result.isError and "unavailable" in text_of(result).lower()


async def test_b6_search_output_is_capped(session_for, backend):
    backend.body = {"offers": [{"id": str(i)} for i in range(50)], "partial": False}
    async with session_for("t") as s:
        result = await s.call_tool(
            "search_options",
            {
                "trip_id": TRIP,
                "category": "activity",
                "starts_on": "2031-02-10",
                "ends_on": "2031-02-10",
                "travelers": 2,
            },
        )
    data = result.structuredContent or {}
    assert len(data["offers"]) == 20 and data["truncated"] is True


async def test_b2_the_guard_refuses_anything_outside_the_allowlist():
    from travel_mcp.server import ALLOWED_REQUESTS

    def allowed(method, path):
        return any(method == m and rx.match(path) for m, rx in ALLOWED_REQUESTS)

    base = f"/api/trips/{TRIP}"
    assert allowed("GET", base) and allowed("POST", f"{base}/search")
    for method, path in [
        ("POST", f"{base}/checkout"),
        ("POST", f"{base}/itinerary/items"),
        ("DELETE", f"{base}/itinerary/items/{TRIP}"),
        ("PUT", f"{base}/itinerary/order"),
        ("PATCH", base),
        ("POST", f"{base}/documents"),
        ("POST", f"{base}/bookings/{TRIP}/refresh"),
        ("GET", f"{base}/members"),
        ("GET", "/api/auth/login"),
        ("POST", base),
        ("GET", f"{base}/events"),
    ]:
        assert not allowed(method, path), (method, path)


async def test_b7_validation_errors_tell_the_model_which_field_is_wrong(session_for, backend):
    """Found with a real model: 'The request was not valid' gave it no way to fix a missing origin."""
    backend.status = 422
    backend.body = {
        "code": "VALIDATION_ERROR",
        "message": "The request is invalid.",
        "requestId": "abc",
        "errors": [{"field": "origin", "message": "is required for transport searches"}],
        "trace": "/srv/app.py SECRET_INTERNAL",
    }
    async with session_for("t") as s:
        result = await s.call_tool("get_trip", {"trip_id": TRIP})
    text = text_of(result)
    assert result.isError
    assert "origin" in text and "required for transport" in text
    assert "SECRET_INTERNAL" not in text and "/srv" not in text and "abc" not in text


async def test_search_options_description_says_origin_is_required_for_transport(session_for):
    async with session_for("t") as s:
        tools = {t.name: t for t in (await s.list_tools()).tools}
    assert "origin" in (tools["search_options"].description or "").lower()
