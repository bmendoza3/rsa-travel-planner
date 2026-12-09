import json
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request, Response
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from .api import assistant, auth, bookings, budget, documents, events, itinerary, search, trips
from .config import Settings, get_settings
from .errors import AppError, install_error_handlers
from .services.llm import build_llm
from .services.queue import PostgresJobQueue

MAX_BODY_BYTES = 64 * 1024


def create_app(
    settings: Settings | None = None,
    clock: Callable[[], datetime] | None = None,
    sleep: Callable[[float], None] | None = None,
    renderer: Any = None,
    llm: Any = None,
) -> FastAPI:
    settings = settings or get_settings()
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to a random value of at least 32 characters.")
    engine = create_engine(settings.database_url, pool_pre_ping=True)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="Travel planning API", lifespan=lifespan)
    app.state.settings = settings
    app.state.clock = clock or (lambda: datetime.now(UTC))
    app.state.sleep = sleep or time.sleep
    app.state.queue = PostgresJobQueue(app.state.clock)
    app.state.renderer = renderer
    app.state.llm = llm or build_llm(
        settings.llm_provider,
        settings.llm_base_url,
        settings.llm_api_key,
        settings.llm_model,
        settings.llm_timeout_seconds,
    )
    app.state.assistant_windows = defaultdict(deque)
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker(engine, expire_on_commit=False)
    install_error_handlers(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request.state.request_id = uuid.uuid4().hex
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            err = AppError(413, "PAYLOAD_TOO_LARGE", "Request body too large.")
            body = json.dumps(
                {"code": err.code, "message": err.message, "requestId": request.state.request_id}
            )
            return Response(body, status_code=413, media_type="application/json")
        response: Response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> Response:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            logging.getLogger("travel").exception("readiness check failed")
            return Response(
                '{"status":"unavailable"}', status_code=503, media_type="application/json"
            )
        return Response('{"status":"ready"}', media_type="application/json")

    app.include_router(auth.router)
    app.include_router(trips.router)
    app.include_router(search.router)
    app.include_router(itinerary.router)
    app.include_router(bookings.router)
    app.include_router(budget.router)
    app.include_router(documents.router)
    app.include_router(events.router)
    app.include_router(assistant.router)
    return app
