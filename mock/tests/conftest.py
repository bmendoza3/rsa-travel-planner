from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from mock_provider.app import create_app

NOW = datetime(2031, 1, 1, 12, 0, tzinfo=UTC)
AUTH = {"Authorization": "Bearer travel-demo-token"}


def make_client(now: datetime = NOW, control: bool = True, db_path: str = ":memory:") -> TestClient:
    return TestClient(create_app(now=now, control_enabled=control, db_path=db_path))


@pytest.fixture
def client() -> Iterator[TestClient]:
    with make_client() as c:
        yield c


@pytest.fixture
def body() -> dict[str, object]:
    return {
        "category": "accommodation",
        "destination": "Lisbon",
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-12",
        "travelers": 2,
    }


def search(client: TestClient, payload: dict[str, object], headers: dict[str, str] | None = AUTH):  # type: ignore[no-untyped-def]
    return client.post("/v1/offers/search", json=payload, headers=headers or {})


def set_mode(client: TestClient, provider: str, mode: str, delay_ms: int = 0) -> None:
    r = client.put(
        f"/_control/suppliers/{provider}", json={"mode": mode, "delayMs": delay_ms}, headers=AUTH
    )
    assert r.status_code == 204, r.text
