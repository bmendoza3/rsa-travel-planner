import time
from collections import deque
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from ..deps import Access, require_trip_role
from ..errors import AppError
from ..services.assistant import AssistantUnavailable, run_assistant
from ..services.llm import LLMError

router = APIRouter(prefix="/api/trips")


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class AssistantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=2000)
    history: list[Turn] = Field(default_factory=list, max_length=10)


def _rate_limited(request: Request, user_id: str, limit: int) -> bool:
    """Sliding one-minute window per user (in memory: per process, documented limit)."""
    windows: dict[str, deque[float]] = request.app.state.assistant_windows
    now = time.monotonic()
    window = windows[user_id]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= limit:
        return True
    window.append(now)
    return False


@router.post("/{trip_id}/assistant")
async def ask_assistant(
    body: AssistantIn,
    request: Request,
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
) -> dict[str, Any]:
    settings = request.app.state.settings
    if _rate_limited(request, str(access.user.id), settings.assistant_rate_per_minute):
        raise AppError(429, "RATE_LIMITED", "Too many assistant requests. Try again in a minute.")
    token = request.headers["authorization"].split(" ", 1)[1].strip()
    try:
        result = await run_assistant(
            request.app.state.llm,
            settings.mcp_url,
            token,
            access.trip.id,
            body.message,
            [(t.role, t.content) for t in body.history],
            settings.assistant_max_steps,
        )
    except AssistantUnavailable:
        raise AppError(
            503, "ASSISTANT_UNAVAILABLE", "The trip tools are unavailable right now."
        ) from None
    except LLMError as exc:
        raise AppError(502, "ASSISTANT_MODEL_ERROR", str(exc)) from None
    return {
        "answer": result.answer,
        "toolCalls": [
            {"name": t.name, "ok": t.ok, **({"error": t.error} if t.error else {})}
            for t in result.tool_calls
        ],
        "limitations": result.limitations,
    }
