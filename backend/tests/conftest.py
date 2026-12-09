import base64
import json
import os
import socket
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from travel.config import Settings
from travel.main import create_app
from travel.seed import seed_users

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://travel:travel@localhost:5433/travel_test"
)
JWT_SECRET = "test-secret-with-more-than-thirty-two-bytes-0123456789"  # noqa: S105
PASSWORD = "demo-password"  # noqa: S105
ROOT = Path(__file__).resolve().parents[1]
EMAILS = {
    "ana": "ana@example.com",
    "beto": "beto@example.com",
    "carla": "carla@example.com",
    "dan": "dan@example.com",
}


def _ensure_database() -> None:
    url = make_url(TEST_DB_URL)
    admin = create_engine(url.set(database="travel"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname=:n"), {"n": url.database}
        ).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _schema() -> None:
    _ensure_database()
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL.replace("%", "%%"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


MOCK_DIR = ROOT.parent / "mock"
MOCK_AUTH = {"Authorization": "Bearer travel-demo-token"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class MockProvider:
    url: str

    def set_mode(self, provider: str, mode: str, delay_ms: int = 0) -> None:
        base = self.url.removesuffix("/v1")
        r = httpx.put(
            f"{base}/_control/suppliers/{provider}",
            json={"mode": mode, "delayMs": delay_ms},
            headers=MOCK_AUTH,
        )
        assert r.status_code == 204, r.text

    def set_offer(
        self, offer_id: str, price: str | None = None, available: bool | None = None
    ) -> None:
        body = {k: v for k, v in (("price", price), ("available", available)) if v is not None}
        base = self.url.removesuffix("/v1")
        r = httpx.put(f"{base}/_control/offers/{offer_id}", json=body, headers=MOCK_AUTH)
        assert r.status_code == 204, r.text

    def booking_mode(self, **body: object) -> None:
        base = self.url.removesuffix("/v1")
        r = httpx.put(f"{base}/_control/bookings", json=body, headers=MOCK_AUTH)
        assert r.status_code == 204, r.text

    def reads_mode(self, behavior: str) -> None:
        base = self.url.removesuffix("/v1")
        r = httpx.put(f"{base}/_control/reads", json={"behavior": behavior}, headers=MOCK_AUTH)
        assert r.status_code == 204, r.text

    def resolve(self, outcome: str, **extra: object) -> None:
        base = self.url.removesuffix("/v1")
        r = httpx.post(
            f"{base}/_control/bookings/resolve",
            json={"outcome": outcome, **extra},
            headers=MOCK_AUTH,
        )
        assert r.status_code == 204, r.text

    def booking_by_reference(self, reference: str) -> dict[str, object] | None:
        r = httpx.get(f"{self.url}/bookings/by-reference/{reference}", headers=MOCK_AUTH)
        return r.json() if r.status_code == 200 else None

    def reset(self) -> None:
        httpx.post(f"{self.url.removesuffix('/v1')}/_control/reset", headers=MOCK_AUTH)


@pytest.fixture(scope="session")
def mock_provider() -> Iterator[MockProvider]:
    """The real provider mock as a separate process: the backend only sees its HTTP contract."""
    port = _free_port()
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env.update(MOCK_NOW="2031-01-01T12:00:00+00:00", MOCK_CONTROL_ENABLED="true")
    proc = subprocess.Popen(
        [
            "uv",
            "run",
            "--project",
            str(MOCK_DIR),
            "uvicorn",
            "mock_provider.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
        cwd=MOCK_DIR,
    )
    url = f"http://127.0.0.1:{port}/v1"
    for _ in range(200):
        try:
            httpx.post(f"{url}/offers/search", timeout=0.5)
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.terminate()
        raise RuntimeError("mock provider did not start")
    yield MockProvider(url)
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(autouse=True)
def _reset_mock(mock_provider: MockProvider) -> None:
    mock_provider.reset()


@dataclass
class FakeProvider:
    url: str
    requests: list[dict[str, object]] = field(default_factory=list)


@pytest.fixture
def fake_provider() -> Iterator[Callable[[int, object], FakeProvider]]:
    """A tiny HTTP server answering every request with a fixed status/body; records requests."""
    servers: list[HTTPServer] = []

    def start(status: int, body: object) -> FakeProvider:
        fake = FakeProvider(url="")

        class Handler(BaseHTTPRequestHandler):
            def _respond(self) -> None:
                raw = self.rfile.read(int(self.headers.get("content-length", 0)))
                fake.requests.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "body": json.loads(raw or b"{}"),
                        "auth": self.headers.get("authorization"),
                        "idempotency_key": self.headers.get("idempotency-key"),
                    }
                )
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_POST = _respond  # noqa: N815
            do_GET = _respond  # noqa: N815

            def log_message(self, *args: object) -> None:
                return

        server = HTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        fake.url = f"http://127.0.0.1:{server.server_port}/v1"
        return fake

    yield start
    for s in servers:
        s.shutdown()


@pytest.fixture
def settings(mock_provider: MockProvider, tmp_path: Path) -> Settings:
    return Settings(
        database_url=TEST_DB_URL,
        jwt_secret=JWT_SECRET,
        jwt_ttl_seconds=3600,
        seed_password=PASSWORD,
        provider_base_url=mock_provider.url,
        provider_token="travel-demo-token",
        provider_timeout_seconds=2.0,
        booking_retry_backoff_seconds=0.0,
        storage_dir=str(tmp_path / "storage"),
    )


@pytest.fixture
def db(settings: Settings) -> Iterator[Session]:
    engine = create_engine(settings.database_url)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE trip_members, trips, users, jobs RESTART IDENTITY CASCADE"))
    with Session(engine) as session:
        seed_users(session, PASSWORD)
        yield session
    engine.dispose()


@pytest.fixture
def client(settings: Settings, db: Session) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as c:
        yield c


def login(client: TestClient, who: str, password: str = PASSWORD) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": EMAILS[who], "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['accessToken']}"}


@pytest.fixture
def ana(client: TestClient) -> dict[str, str]:
    return login(client, "ana")


@pytest.fixture
def beto(client: TestClient) -> dict[str, str]:
    return login(client, "beto")


@pytest.fixture
def carla(client: TestClient) -> dict[str, str]:
    return login(client, "carla")


@pytest.fixture
def dan(client: TestClient) -> dict[str, str]:
    return login(client, "dan")


def trip_body(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "name": "Iberia 2031",
        "destinations": ["Lisbon", "Barcelona"],
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-20",
        "budget": "3500.00",
    }
    body.update(over)
    return body


def make_trip(client: TestClient, headers: dict[str, str], **over: object) -> dict[str, object]:
    r = client.post("/api/trips", json=trip_body(**over), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def forged_tokens(user_id: uuid.UUID) -> dict[str, str]:
    now = datetime.now(UTC)
    claims = {"sub": str(user_id), "exp": now + timedelta(hours=1)}

    def b64(d: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    return {
        "wrong_signature": jwt.encode(claims, "another-secret-another-secret-0123456789", "HS256"),
        "expired": jwt.encode(
            {"sub": str(user_id), "exp": now - timedelta(minutes=1)}, JWT_SECRET, "HS256"
        ),
        "alg_none": f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': str(user_id)})}.",
        "garbage": "not-a-jwt",
    }


@pytest.fixture
def ana_for() -> Callable[[TestClient], dict[str, str]]:
    """Log in as ana on a client built from a customized app."""
    return lambda c: login(c, "ana")


@pytest.fixture
def trip_for() -> Callable[[TestClient, dict[str, str]], str]:
    return lambda c, headers: str(make_trip(c, headers, destinations=["Lisbon"])["id"])


@dataclass
class FakeClock:
    now: datetime

    def __call__(self) -> datetime:
        return self.now
