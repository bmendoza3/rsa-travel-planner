"""Job queue in PostgreSQL (ADR 0001 #5). The interface is what the rest of the code uses;
a Redis/SQS implementation can replace it without touching callers.

Semantics: at-least-once. `claim` leases a job (FOR UPDATE SKIP LOCKED); a worker that dies
leaves an expired lease and the job is claimable again. Handlers must therefore be idempotent.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..ids import new_id
from ..models import Job

MAX_ERROR_CHARS = 500


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


class PostgresJobQueue:
    def __init__(
        self,
        clock: Callable[[], datetime],
        backoff_seconds: float = 5.0,
        lease_seconds: float = 120.0,
    ) -> None:
        self._clock = clock
        self._backoff = backoff_seconds
        self._lease = lease_seconds

    def enqueue(
        self,
        session: Session,
        kind: str,
        payload: dict[str, Any],
        dedupe_key: str | None = None,
        max_attempts: int = 3,
    ) -> uuid.UUID:
        now = self._clock()
        job = Job(
            id=new_id(),
            kind=kind,
            payload=payload,
            status="queued",
            attempts=0,
            max_attempts=max_attempts,
            run_at=now,
            dedupe_key=dedupe_key,
            created_at=now,
            updated_at=now,
        )
        try:
            with session.begin_nested():
                session.add(job)
        except IntegrityError:
            existing = session.scalar(
                select(Job.id).where(
                    Job.dedupe_key == dedupe_key, Job.status.in_(("queued", "running"))
                )
            )
            if existing is None:  # the active job finished between the insert and the lookup
                return self.enqueue(session, kind, payload, dedupe_key, max_attempts)
            return existing
        return job.id

    def claim(self, session: Session, worker_id: str) -> ClaimedJob | None:
        now = self._clock()
        session.execute(
            text(
                "UPDATE jobs SET status='dead', last_error='lease expired after max attempts', "
                "updated_at=:now WHERE status='running' AND leased_until < :now "
                "AND attempts >= max_attempts"
            ),
            {"now": now},
        )
        row = session.execute(
            text(
                "UPDATE jobs SET status='running', attempts=attempts+1, locked_by=:w, "
                "leased_until=:lease, updated_at=:now WHERE id = ("
                "  SELECT id FROM jobs WHERE (status='queued' AND run_at <= :now) "
                "  OR (status='running' AND leased_until < :now) "
                "  ORDER BY run_at, created_at FOR UPDATE SKIP LOCKED LIMIT 1) "
                "RETURNING id, kind, payload, attempts, max_attempts"
            ),
            {"w": worker_id, "now": now, "lease": now + timedelta(seconds=self._lease)},
        ).first()
        if row is None:
            return None
        return ClaimedJob(row.id, row.kind, row.payload, row.attempts, row.max_attempts)

    def complete(self, session: Session, job_id: uuid.UUID) -> None:
        session.execute(
            text("UPDATE jobs SET status='done', leased_until=NULL, updated_at=:now WHERE id=:i"),
            {"i": job_id, "now": self._clock()},
        )

    def fail(self, session: Session, job_id: uuid.UUID, error: str) -> None:
        now = self._clock()
        session.execute(
            text(
                "UPDATE jobs SET last_error=:e, leased_until=NULL, updated_at=:now, "
                "status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END, "
                "run_at = CASE WHEN attempts >= max_attempts THEN run_at "
                "ELSE :now + (:backoff * attempts) * interval '1 second' END WHERE id=:i"
            ),
            {"i": job_id, "e": error[:MAX_ERROR_CHARS], "now": now, "backoff": self._backoff},
        )
