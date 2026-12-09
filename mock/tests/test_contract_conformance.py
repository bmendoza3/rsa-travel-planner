"""Schema-level conformance of the mock against the *unchanged* supplied contract.

Proves response shapes/status codes match the OpenAPI; business rules are covered in
test_search.py. Runs against a real HTTP server (uvicorn) on a free port.
"""

import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import schemathesis
import uvicorn
from schemathesis.specs.openapi.checks import positive_data_acceptance

from mock_provider.app import create_app

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "provider" / "openAPI.json"
AUTH = {"Authorization": "Bearer travel-demo-token"}


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(now=datetime(2031, 1, 1, 12, 0, tzinfo=UTC), control_enabled=False)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/v1"
    for _ in range(100):
        try:
            httpx.post(f"{url}/offers/search", timeout=0.5)
            break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield url
    server.should_exit = True
    thread.join(timeout=5)


schema = schemathesis.openapi.from_path(str(CONTRACT)).include(path="/offers/search")


@schema.parametrize()
def test_search_conforms_to_contract(case: schemathesis.Case, base_url: str) -> None:
    # positive_data_acceptance is excluded on purpose: the contract itself rejects schema-valid
    # requests (unknown/mismatched providerId -> 400; transport without origin -> 400). Those
    # rules are not expressible in the schema and are covered by test_search.py (B2).
    case.call_and_validate(
        base_url=base_url, headers=AUTH, excluded_checks=[positive_data_acceptance]
    )
