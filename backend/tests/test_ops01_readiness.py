"""OPS-01: liveness, readiness and orderly worker shutdown."""

import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from conftest import JWT_SECRET, TEST_DB_URL
from travel.config import Settings
from travel.main import create_app
from travel.services.queue import PostgresJobQueue
from travel.worker import WorkerContext, run_pending

ROOT = Path(__file__).resolve().parents[1]


def test_healthz_needs_no_auth_and_no_database(settings: Settings) -> None:
    broken = settings.model_copy(
        update={"database_url": "postgresql+psycopg://x:x@127.0.0.1:1/none"}
    )
    with TestClient(create_app(broken)) as c:
        r = c.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_readyz_ok(client: TestClient) -> None:
    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


def test_readyz_db_down_is_503_without_details(settings: Settings) -> None:
    broken = settings.model_copy(
        update={"database_url": "postgresql+psycopg://x:secretpw@127.0.0.1:1/none"}
    )
    with TestClient(create_app(broken)) as c:
        r = c.get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"status": "unavailable"}
    assert "secretpw" not in r.text and "127.0.0.1" not in r.text


def test_worker_stops_between_jobs(settings: Settings, db: object) -> None:
    engine = create_engine(TEST_DB_URL)
    factory = sessionmaker(engine, expire_on_commit=False)
    clock = lambda: datetime.now(UTC)  # noqa: E731
    queue = PostgresJobQueue(clock)
    stop = threading.Event()
    done: list[str] = []

    def handler(_s: object, payload: dict[str, object], _c: object) -> None:
        done.append(str(payload["n"]))
        stop.set()  # shutdown requested while this job is running

    for n in (1, 2):
        with factory.begin() as s:
            queue.enqueue(s, "t.job", {"n": n}, dedupe_key=f"k{n}-{uuid.uuid4().hex}")
    ctx = WorkerContext(
        settings=settings,
        clock=clock,
        queue=queue,
        session_factory=factory,
        handlers={"t.job": handler},
    )
    handled = run_pending(ctx, stop=stop)
    assert handled == 1 and done == ["1"]  # current job finished, the next one not claimed
    with factory() as s:
        rows = s.execute(text("SELECT status FROM jobs ORDER BY created_at, id")).scalars().all()
    assert sorted(rows) == ["done", "queued"]
    engine.dispose()


def test_worker_process_exits_cleanly_on_sigterm(settings: Settings, db: object) -> None:
    env = {
        **os.environ,
        "DATABASE_URL": TEST_DB_URL,
        "JWT_SECRET": JWT_SECRET,
        "WORKER_POLL_SECONDS": "0.2",
        "STORAGE_DIR": settings.storage_dir,
    }
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "travel.worker"],
        cwd=ROOT,
        env=env,
        stderr=subprocess.PIPE,
    )
    time.sleep(2.0)  # let it start and enter its loop
    assert proc.poll() is None, proc.stderr.read().decode() if proc.stderr else ""
    proc.send_signal(signal.SIGTERM)
    code = proc.wait(timeout=10)
    assert code == 0
