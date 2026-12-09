"""US-11 B13 — OpenAI-compatible adapter against a fake chat-completions server."""

import asyncio
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from travel.services.llm import (
    ChatMessage,
    FakeLLM,
    LLMError,
    OpenAICompatibleClient,
    ToolCall,
    ToolSpec,
    build_llm,
)

SECRET = "sk-test-very-secret"
TOOLS = [
    ToolSpec(
        "get_trip", "Trip info", {"type": "object", "properties": {"trip_id": {"type": "string"}}}
    )
]


@pytest.fixture
def server():
    state = {"status": 200, "body": {}, "requests": [], "delay": 0.0}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            raw = self.rfile.read(int(self.headers["content-length"]))
            state["requests"].append(
                {
                    "path": self.path,
                    "auth": self.headers.get("authorization"),
                    "body": json.loads(raw),
                }
            )
            if state["delay"]:
                import time

                time.sleep(state["delay"])
            payload = json.dumps(state["body"]).encode()
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *a):
            return

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{srv.server_port}/v1"
    yield state
    srv.shutdown()


def client(server, timeout=2.0):
    return OpenAICompatibleClient(server["url"], SECRET, "some-model", timeout)


def run(coro):
    return asyncio.run(coro)


def test_text_reply_and_request_shape(server):
    server["body"] = {"choices": [{"message": {"content": "hello"}}]}
    reply = run(
        client(server).complete([ChatMessage("system", "s"), ChatMessage("user", "hi")], TOOLS)
    )
    assert reply.text == "hello" and reply.tool_calls == ()
    req = server["requests"][0]
    assert req["path"] == "/v1/chat/completions" and req["auth"] == f"Bearer {SECRET}"
    assert (
        req["body"]["model"] == "some-model"
        and req["body"]["tools"][0]["function"]["name"] == "get_trip"
    )
    assert [m["role"] for m in req["body"]["messages"]] == ["system", "user"]


def test_tool_calls_are_mapped_both_ways(server):
    server["body"] = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "c1",
                            "type": "function",
                            "function": {"name": "get_trip", "arguments": '{"trip_id": "abc"}'},
                        }
                    ],
                }
            }
        ]
    }
    msgs = [
        ChatMessage("user", "q"),
        ChatMessage("assistant", None, tool_calls=(ToolCall("p", "get_trip", {"trip_id": "z"}),)),
        ChatMessage("tool", "result", tool_call_id="p"),
    ]
    reply = run(client(server).complete(msgs, TOOLS))
    assert reply.tool_calls == (ToolCall("c1", "get_trip", {"trip_id": "abc"}),)
    sent = server["requests"][0]["body"]["messages"]
    assert (
        sent[1]["tool_calls"][0]["function"]["arguments"] == '{"trip_id": "z"}'
        and sent[2]["tool_call_id"] == "p"
    )


@pytest.mark.parametrize("status", [400, 401, 429, 500])
def test_http_errors_become_safe_llm_errors_without_the_key(server, status, caplog):
    server["status"], server["body"] = status, {"error": f"bad key {SECRET}"}
    caplog.set_level(logging.DEBUG)
    with pytest.raises(LLMError) as err:
        run(client(server).complete([ChatMessage("user", "hi")], TOOLS))
    assert SECRET not in str(err.value) and SECRET not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {"id": "1", "function": {"name": "x", "arguments": "not json"}}
                        ]
                    }
                }
            ]
        },
        {
            "choices": [
                {
                    "message": {
                        "tool_calls": [{"id": "1", "function": {"name": "x", "arguments": "[1]"}}]
                    }
                }
            ]
        },
    ],
)
def test_malformed_answers_are_llm_errors(server, body):
    server["body"] = body
    with pytest.raises(LLMError):
        run(client(server).complete([ChatMessage("user", "hi")], TOOLS))


def test_timeout_and_unreachable(server):
    server["delay"], server["body"] = 1.0, {"choices": [{"message": {"content": "late"}}]}
    with pytest.raises(LLMError, match="in time"):
        run(client(server, timeout=0.2).complete([ChatMessage("user", "hi")], TOOLS))
    with pytest.raises(LLMError, match="unreachable"):
        run(
            OpenAICompatibleClient("http://127.0.0.1:1/v1", SECRET, "m", 1.0).complete(
                [ChatMessage("user", "hi")], TOOLS
            )
        )


def test_factory_selects_providers_and_validates_config():
    assert isinstance(build_llm("fake", "", "", "", 1), FakeLLM)
    assert isinstance(
        build_llm("openai_compatible", "http://x/v1", "k", "m", 1), OpenAICompatibleClient
    )
    with pytest.raises(LLMError):
        build_llm("openai_compatible", "", "k", "", 1)
    with pytest.raises(LLMError):
        build_llm("mystery", "", "", "", 1)
