import base64
import json
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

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


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=TEST_DB_URL,
        jwt_secret=JWT_SECRET,
        jwt_ttl_seconds=3600,
        seed_password=PASSWORD,
    )


@pytest.fixture
def db(settings: Settings) -> Iterator[Session]:
    engine = create_engine(settings.database_url)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE trip_members, trips, users RESTART IDENTITY CASCADE"))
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
