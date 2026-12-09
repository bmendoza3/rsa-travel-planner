"""LLM abstraction. Everything outside this module speaks only these types (no provider SDKs)."""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol

import httpx

log = logging.getLogger("travel.llm")


class LLMError(Exception):
    """The model could not produce a reply (safe message; never contains keys)."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None


@dataclass(frozen=True)
class LLMReply:
    text: str | None = None
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)


class LLMClient(Protocol):
    async def complete(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> LLMReply: ...


# --------------------------------------------------------------------------- OpenAI-compatible
class OpenAICompatibleClient:
    """Chat Completions with tool calling: works with Groq, OpenAI, vLLM, Ollama gateways, ..."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float,
        *,
        rate_limit_retries: int = 2,
        max_retry_after: float = 20.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not (base_url and model):
            raise LLMError("LLM_BASE_URL and LLM_MODEL are required for this provider.")
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key, self._model, self._timeout = api_key, model, timeout
        self._retries, self._max_retry_after, self._sleep = (
            rate_limit_retries,
            max_retry_after,
            sleep,
        )

    async def complete(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> LLMReply:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [self._message(m) for m in messages],
            "temperature": 0,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        attempt = 0
        while True:
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(self._url, json=payload, headers=headers)
            except httpx.TimeoutException:
                raise LLMError("The model did not answer in time.") from None
            except httpx.HTTPError:
                raise LLMError("The model service is unreachable.") from None
            if response.status_code == 429 and attempt < self._retries:
                attempt += 1
                await self._sleep(self._retry_delay(response, attempt))
                continue
            break
        if response.status_code != 200:
            log.warning(
                "model service answered %s (%s)", response.status_code, self._error_code(response)
            )
            raise LLMError(f"The model service returned an error ({response.status_code}).")
        return self._parse(response)

    def _retry_delay(self, response: httpx.Response, attempt: int) -> float:
        try:
            wanted = float(response.headers.get("retry-after", ""))
        except ValueError:
            wanted = 2.0 * attempt  # linear backoff when the provider gives no hint
        return min(max(wanted, 0.0), self._max_retry_after)

    @staticmethod
    def _error_code(response: httpx.Response) -> str:
        """Provider error code only (e.g. model_not_found): never the message, never the key."""
        try:
            code = response.json()["error"]["code"]
        except (ValueError, KeyError, TypeError):
            return "unknown"
        return code[:60] if isinstance(code, str) else "unknown"

    @staticmethod
    def _message(m: ChatMessage) -> dict[str, Any]:
        out: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.tool_calls:
            out["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                }
                for c in m.tool_calls
            ]
        if m.tool_call_id:
            out["tool_call_id"] = m.tool_call_id
        return out

    @staticmethod
    def _parse(response: httpx.Response) -> LLMReply:
        try:
            message = response.json()["choices"][0]["message"]
            calls: list[ToolCall] = []
            for raw in message.get("tool_calls") or []:
                args = json.loads(raw["function"].get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be an object")
                calls.append(ToolCall(str(raw["id"]), str(raw["function"]["name"]), args))
            text = message.get("content")
            return LLMReply(text if isinstance(text, str) else None, tuple(calls))
        except (KeyError, IndexError, ValueError, TypeError):
            raise LLMError("The model returned an unreadable answer.") from None


# --------------------------------------------------------------------------- deterministic fakes
class ScriptedLLM:
    """Replays prepared replies (tests: tool misuse, injection, failures)."""

    def __init__(self, replies: list[LLMReply]) -> None:
        self._replies = list(replies)
        self.seen: list[list[ChatMessage]] = []

    async def complete(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> LLMReply:
        self.seen.append(list(messages))
        if not self._replies:
            return LLMReply(text="(script finished)")
        return self._replies.pop(0)


_TRIP_ID = re.compile(r"Trip id: ([0-9a-fA-F-]{36})")
_ACTION_WORDS = re.compile(
    r"\b(book|reserve|buy|purchase|pay|add|remove|delete|cancel|reorder|change|modify)\b", re.I
)
_SEARCH_WORDS = re.compile(
    r"\b(find|search|option|options|hotel|stay|flight|train|transport|activity|activities|tour|"
    r"recommend|suggest|cheaper|alternative|where)\b",
    re.I,
)


class FakeLLM:
    """Deterministic, offline policy. It gathers trip state, optionally searches, and writes an
    answer built only from tool results (so grounding is checkable without a real model)."""

    async def complete(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> LLMReply:
        question = next((m.content or "" for m in reversed(messages) if m.role == "user"), "")
        trip_id = self._trip_id(messages)
        results = self._tool_results(messages)
        names = {t.name for t in tools}
        if not results and "get_trip" in names:
            return LLMReply(
                tool_calls=tuple(
                    ToolCall(f"c-{n}", n, {"trip_id": trip_id})
                    for n in ("get_trip", "list_itinerary", "get_budget", "list_bookings")
                    if n in names
                )
            )
        wants_search = bool(_SEARCH_WORDS.search(question)) and "search_options" in names
        if wants_search and "search_options" not in results:
            trip = results.get("get_trip", {})
            body = self._search_args(question, trip, trip_id)
            if body:
                return LLMReply(tool_calls=(ToolCall("c-search", "search_options", body),))
        return LLMReply(text=self._answer(question, results))

    @staticmethod
    def _trip_id(messages: list[ChatMessage]) -> str:
        for m in messages:
            if m.role == "system" and m.content and (found := _TRIP_ID.search(m.content)):
                return found.group(1)
        return ""

    @staticmethod
    def _tool_results(messages: list[ChatMessage]) -> dict[str, Any]:
        by_call: dict[str, str] = {}
        for m in messages:
            for call in m.tool_calls:
                by_call[call.id] = call.name
        out: dict[str, Any] = {}
        for m in messages:
            if m.role != "tool" or not m.tool_call_id:
                continue
            name = by_call.get(m.tool_call_id, m.tool_call_id)
            raw = (m.content or "").split("\n", 1)[-1].rsplit("\n", 1)[0] if m.content else ""
            try:
                out[name] = json.loads(raw)
            except ValueError:
                out[name] = {"__error__": (m.content or "").strip()}
        return out

    @staticmethod
    def _search_args(question: str, trip: dict[str, Any], trip_id: str) -> dict[str, Any] | None:
        if "startsOn" not in trip:
            return None  # cannot ground a search without the trip dates
        q = question.lower()
        if re.search(r"flight|train|transport|fly", q):
            category = "transport"
        elif re.search(r"activit|tour|do ", q):
            category = "activity"
        else:
            category = "accommodation"
        args: dict[str, Any] = {
            "trip_id": trip_id,
            "category": category,
            "starts_on": trip["startsOn"],
            "ends_on": trip["endsOn"],
            "travelers": 2,
        }
        origin = re.search(r"from ([A-Z][a-zA-Z]+)", question)
        if origin:
            args["origin"] = origin.group(1)
        return args

    # ------------------------------------------------------------------ answer composition
    def _answer(self, question: str, results: dict[str, Any]) -> str:
        lines: list[str] = []
        failed = sorted(n for n, r in results.items() if "__error__" in r)
        trip = results.get("get_trip", {})
        if _ACTION_WORDS.search(question):
            lines.append(
                "I'm read-only: I can't book, add, remove or change anything. "
                "I can review your plan and suggest options you can then choose in the app."
            )
        if "__error__" not in trip and trip:
            lines.append(
                f"Trip: {trip['name']} ({', '.join(trip['destinations'])}), "
                f"{trip['startsOn']} to {trip['endsOn']}, budget {trip['budget']} USD."
            )
        budget = results.get("get_budget", {})
        remaining: Decimal | None = None
        if budget and "__error__" not in budget:
            remaining = Decimal(budget["remaining"]["amount"])
            lines.append(
                f"Budget: total {budget['total']['amount']} USD "
                f"(confirmed {budget['confirmedTotal']['amount']}, "
                f"estimated {budget['estimatedTotal']['amount']}); remaining "
                f"{budget['remaining']['amount']} USD ({budget['status']})."
            )
        itinerary = results.get("list_itinerary", {})
        if itinerary and "__error__" not in itinerary:
            issues = itinerary.get("issues", [])
            lines.append(f"Itinerary: {len(itinerary.get('items', []))} item(s).")
            for issue in issues:
                lines.append(f"- Gap/conflict [{issue['code']}]: {issue['message']}")
        bookings = results.get("list_bookings", {})
        if bookings and "__error__" not in bookings:
            for b in bookings.get("bookings", []):
                note = (
                    " (unresolved: do not assume it is booked)" if b["status"] == "unknown" else ""
                )
                lines.append(f"- Booking {b['itemTitle']}: {b['status']}{note}")
        if "search_options" in results:
            lines += self._search_lines(results["search_options"], remaining)
        if failed:
            lines.append(
                "I could not retrieve: " + ", ".join(failed) + ". "
                "Anything depending on that is unknown, not confirmed."
            )
        if not lines:
            lines.append("I could not retrieve any trip information, so I can't advise right now.")
        return "\n".join(lines)

    @staticmethod
    def _search_lines(result: dict[str, Any], remaining: Decimal | None) -> list[str]:
        if "__error__" in result:
            return [f"I could not search options right now: {result['__error__']}"]
        offers = [o for o in result.get("offers", []) if o.get("available")]
        if not offers:
            return [
                "No suitable options were found for these dates; I won't suggest anything else."
            ]
        out = ["Options found (quotes, not bookings; prices cover the whole option):"]
        for o in sorted(offers, key=lambda o: Decimal(o["price"]["amount"]))[:3]:
            price = Decimal(o["price"]["amount"])
            fit = ""
            if remaining is not None:
                fit = (
                    " - fits the remaining budget"
                    if price <= remaining
                    else f" - exceeds the remaining budget by {price - remaining:.2f} USD"
                )
            restrictions = (
                f" Restrictions: {'; '.join(o['restrictions'])}." if o.get("restrictions") else ""
            )
            out.append(
                f"- {o['title']}: {o['price']['amount']} USD, {o['startsAt'][:16]} to "
                f"{o['endsAt'][:16]}, valid until {o['validUntil'][:16]}{fit}.{restrictions}"
            )
        if result.get("status") == "partial":
            out.append("Some suppliers did not answer, so this list may be incomplete.")
        return out


def build_llm(provider: str, base_url: str, api_key: str, model: str, timeout: float) -> LLMClient:
    if provider == "fake":
        return FakeLLM()
    if provider == "openai_compatible":
        return OpenAICompatibleClient(base_url, api_key, model, timeout)
    raise LLMError(f"Unknown LLM_PROVIDER '{provider}' (use 'fake' or 'openai_compatible').")
