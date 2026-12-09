"""Shared live stack for end-to-end tests: real backend (uvicorn) + real MCP process + mock."""

import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from conftest import JWT_SECRET, PASSWORD, TEST_DB_URL
from travel.config import Settings
from travel.main import create_app
from travel.services.llm import FakeLLM

MCP_DIR = Path(__file__).resolve().parents[2] / "mcp"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_port(port: int, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise RuntimeError(f"port {port} did not open")


@pytest.fixture(scope="module")
def stack(mock_provider, tmp_path_factory):
    backend_port, mcp_port = free_port(), free_port()
    settings = Settings(
        database_url=TEST_DB_URL,
        jwt_secret=JWT_SECRET,
        seed_password=PASSWORD,
        provider_base_url=mock_provider.url,
        provider_timeout_seconds=2.0,
        mcp_url=f"http://127.0.0.1:{mcp_port}/mcp",
        assistant_rate_per_minute=1000,
        storage_dir=str(tmp_path_factory.mktemp("storage")),
    )
    mcp = subprocess.Popen(  # noqa: S603
        ["uv", "run", "--project", str(MCP_DIR), "python", "-m", "travel_mcp"],  # noqa: S607
        env={
            **os.environ,
            "BACKEND_URL": f"http://127.0.0.1:{backend_port}",
            "MCP_PORT": str(mcp_port),
            "MCP_HOST": "127.0.0.1",
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    app = create_app(settings)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=backend_port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    wait_port(backend_port)
    wait_port(mcp_port)
    yield {"app": app, "url": f"http://127.0.0.1:{backend_port}", "settings": settings}
    server.should_exit = True
    mcp.terminate()
    mcp.wait(timeout=10)
    thread.join(timeout=5)


@pytest.fixture
def api(stack, db):  # `db` truncates and re-seeds users for every test
    original = stack["app"].state.llm
    stack["app"].state.llm = FakeLLM()
    stack["app"].state.assistant_windows.clear()
    with httpx.Client(base_url=stack["url"], timeout=30) as c:
        yield c
    stack["app"].state.llm = original
