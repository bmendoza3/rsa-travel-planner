import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from ..deps import Access, get_session, require_trip_role
from ..models import TripEvent, TripMember

router = APIRouter(prefix="/api/trips")
REPLAY_LIMIT = 500


def _frame(event: str, data: dict[str, Any], event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def _parse_last_id(raw: str | None) -> int | None:
    if raw is None or not raw.isdigit() or len(raw) > 18:
        return None
    return int(raw)


def _poll(
    factory: sessionmaker[Session], trip_id: Any, user_id: Any, after: int
) -> tuple[bool, list[TripEvent], int]:
    """One short transaction: still a member? new events after the cursor, newest id."""
    with factory() as session:
        member = session.scalar(
            select(TripMember.user_id).where(
                TripMember.trip_id == trip_id, TripMember.user_id == user_id
            )
        )
        if member is None:
            return False, [], after
        rows = list(
            session.scalars(
                select(TripEvent)
                .where(TripEvent.trip_id == trip_id, TripEvent.id > after)
                .order_by(TripEvent.id)
                .limit(REPLAY_LIMIT + 1)
            )
        )
        newest = session.scalar(
            select(func.coalesce(func.max(TripEvent.id), 0)).where(TripEvent.trip_id == trip_id)
        )
        for row in rows:
            session.expunge(row)
        return True, rows, int(newest or 0)


@router.get("/{trip_id}/events")
async def trip_events(
    request: Request,
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> StreamingResponse:
    trip_id, user_id = access.trip.id, access.user.id
    session.close()  # do not hold a pooled connection for the whole stream
    settings = request.app.state.settings
    factory = request.app.state.sessionmaker
    last_header = _parse_last_id(request.headers.get("last-event-id"))

    async def stream() -> AsyncIterator[str]:
        deadline = time.monotonic() + settings.sse_max_seconds
        beat = time.monotonic() + settings.sse_heartbeat_seconds
        member, _, newest = await asyncio.to_thread(factory_poll, trip_id, user_id, 0)
        if not member:
            return
        cursor = last_header if last_header is not None else newest
        yield _frame("ready", {"lastEventId": cursor})
        while time.monotonic() < deadline and not await request.is_disconnected():
            member, rows, newest = await asyncio.to_thread(factory_poll, trip_id, user_id, cursor)
            if not member:
                return  # membership revoked: stop sending
            if len(rows) > REPLAY_LIMIT:
                cursor = newest
                yield _frame("reset", {"lastEventId": cursor})
                continue
            for row in rows:
                cursor = row.id
                data = {"topic": row.topic, "ref": row.ref, "version": row.version}
                yield _frame("invalidate", data, row.id)
            if time.monotonic() >= beat:
                yield ": heartbeat\n\n"
                beat = time.monotonic() + settings.sse_heartbeat_seconds
            await asyncio.sleep(settings.sse_poll_seconds)

    def factory_poll(tid: Any, uid: Any, after: int) -> tuple[bool, list[TripEvent], int]:
        return _poll(factory, tid, uid, after)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
