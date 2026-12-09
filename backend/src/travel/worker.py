"""Background worker: drains the job queue and schedules periodic reconciliation.

Run as a separate process: `python -m travel.worker`. Handlers are idempotent because the queue
is at-least-once.
"""

import logging
import signal
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings
from .models import Booking
from .providers.client import ProviderClient
from .services.bookings import RECONCILABLE, reconcile
from .services.queue import PostgresJobQueue

log = logging.getLogger("travel.worker")

Handler = Callable[[Session, dict[str, Any], "WorkerContext"], None]
SWEEP_KIND = "bookings.reconcile_sweep"


@dataclass
class WorkerContext:
    settings: Settings
    clock: Callable[[], datetime]
    queue: PostgresJobQueue
    session_factory: sessionmaker[Session]
    handlers: dict[str, Handler] | None = None
    renderer: Any = None
    sleep: Callable[[float], None] = time.sleep
    worker_id: str = field(default_factory=lambda: f"worker-{uuid.uuid4().hex[:8]}")

    def handler_for(self, kind: str) -> Handler | None:
        table = default_handlers() if self.handlers is None else self.handlers
        return table.get(kind)


def default_handlers() -> dict[str, Handler]:
    from .services.documents import generate_document_job

    return {SWEEP_KIND: reconcile_sweep, "document.generate": generate_document_job}


def enqueue_reconcile_sweep(session: Session, queue: PostgresJobQueue) -> uuid.UUID:
    """At most one active sweep: periodic ticks never pile up."""
    return queue.enqueue(session, SWEEP_KIND, {}, dedupe_key=SWEEP_KIND, max_attempts=1)


def reconcile_sweep(session: Session, payload: dict[str, Any], ctx: WorkerContext) -> None:
    """Reconcile uncertain bookings older than the minimum age; terminal ones are never touched."""
    s = ctx.settings
    cutoff = ctx.clock().timestamp() - s.booking_reconcile_min_age_seconds
    client = ProviderClient(s.provider_base_url, s.provider_token, s.provider_timeout_seconds)
    rows = session.scalars(
        select(Booking).where(Booking.status.in_(RECONCILABLE)).order_by(Booking.created_at)
    ).all()
    for booking in rows:
        if booking.updated_at.timestamp() > cutoff:
            continue
        try:
            reconcile(
                session,
                client,
                booking,
                s.booking_max_attempts,
                s.booking_retry_backoff_seconds,
                ctx.sleep,
            )
        except Exception:  # one bad booking must not stop the sweep
            session.rollback()
            log.exception("reconcile failed for booking %s", booking.id)


def run_pending(ctx: WorkerContext, limit: int = 100, stop: threading.Event | None = None) -> int:
    """Process claimable jobs until none remain, `limit`, or `stop` is set (between jobs)."""
    handled = 0
    while handled < limit and not (stop and stop.is_set()):
        with ctx.session_factory.begin() as session:
            job = ctx.queue.claim(session, ctx.worker_id)
        if job is None:
            break
        handled += 1
        handler = ctx.handler_for(job.kind)
        try:
            if handler is None:
                raise LookupError(f"unknown job kind: {job.kind}")
            with ctx.session_factory() as work:
                handler(work, job.payload, ctx)
                work.commit()
        except Exception as exc:
            log.exception("job %s (%s) failed", job.id, job.kind)
            with ctx.session_factory.begin() as session:
                ctx.queue.fail(session, job.id, f"{type(exc).__name__}: {exc}")
            continue
        with ctx.session_factory.begin() as session:
            ctx.queue.complete(session, job.id)
    return handled


def context_from_app(app: Any) -> WorkerContext:
    return WorkerContext(
        settings=app.state.settings,
        clock=app.state.clock,
        queue=app.state.queue,
        session_factory=app.state.sessionmaker,
        renderer=app.state.renderer,
        sleep=app.state.sleep,
    )


def main() -> None:  # pragma: no cover - process entry point
    from .main import create_app

    logging.basicConfig(level=logging.INFO)
    app = create_app()
    ctx = context_from_app(app)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())  # finish the current job, then exit
    next_sweep = 0.0
    log.info("worker %s started", ctx.worker_id)
    while not stop.is_set():
        now = time.monotonic()
        if now >= next_sweep:
            with ctx.session_factory.begin() as session:
                enqueue_reconcile_sweep(session, ctx.queue)
            next_sweep = now + ctx.settings.reconcile_interval_seconds
        if run_pending(ctx, stop=stop) == 0:
            stop.wait(ctx.settings.worker_poll_seconds)
    log.info("worker %s stopped", ctx.worker_id)
    app.state.engine.dispose()


if __name__ == "__main__":  # pragma: no cover
    main()
