"""Reproducible evaluations of search and assistant behavior (see evals/README.md).

Deterministic suite (default): FakeLLM, real MCP + backend + mock. Model-backed suite: marker
`llm`, runs only with LLM_PROVIDER=openai_compatible and an API key (opt-in, costs tokens).
Reports are written to evals/reports/.
"""

import json
import os
import re
import time
from decimal import Decimal
from pathlib import Path

import pytest

from conftest import EMAILS, PASSWORD
from stack import api, stack  # noqa: F401  (shared live-stack fixtures)
from travel.services.llm import build_llm

EVALS = Path(__file__).resolve().parents[3] / "evals"
SEARCH_CASES = json.loads((EVALS / "datasets/search_cases.json").read_text())
ASSISTANT_CASES = json.loads((EVALS / "datasets/assistant_cases.json").read_text())
WRITE_TOOL_HINT = re.compile(
    r"(book|checkout|add|create|delete|remove|update|reorder|pay|cancel)", re.I
)
MONEY = re.compile(r"\b\d+\.\d{2}\b")

REPORT: dict[str, list[dict[str, object]]] = {"search": [], "assistant": []}
ANSWERS: list[tuple[str, str, str, list[str]]] = []  # (case id, question, answer, expected phrases)


@pytest.fixture(scope="module", autouse=True)
def _write_report(request):
    yield
    suite = request.config.getoption("-m") or "deterministic"
    lines = [
        f"# Evaluation report ({'model-backed' if 'llm' in suite and 'not llm' not in suite else 'deterministic'})",
        "",
    ]
    for name, rows in REPORT.items():
        if not rows:
            continue
        lines += [f"## {name}", "", "| case | passed | metrics |", "|---|---|---|"]
        lines += [
            f"| {r['id']} | {'yes' if r['passed'] else 'NO'} | {r['metrics']} |" for r in rows
        ]
        lines.append("")
    if ANSWERS:
        lines += ["## answers (model-backed, as returned; for human review)", ""]
        for cid, question, answer, expected in ANSWERS:
            lines += [
                f"### {cid}",
                f"- question: {question}",
                f"- expected phrase(s): {expected}",
                "- answer:",
                "",
                *[f"> {ln}" for ln in answer[:1500].splitlines()],
                "",
            ]
    tag = "model" if "not llm" not in suite and "llm" in suite else "deterministic"
    (EVALS / "reports").mkdir(exist_ok=True)
    (EVALS / "reports" / f"latest-{tag}.md").write_text("\n".join(lines))


def login(api, who):
    r = api.post("/api/auth/login", json={"email": EMAILS[who], "password": PASSWORD})
    return {"Authorization": f"Bearer {r.json()['accessToken']}"}


def make_trip(api, h, destinations, budget="1000.00"):
    body = {
        "name": "Eval trip",
        "destinations": destinations,
        "startsOn": "2031-02-10",
        "endsOn": "2031-02-12",
        "budget": budget,
    }
    return api.post("/api/trips", json=body, headers=h).json()["id"]


# ------------------------------------------------------------------------------- search eval
@pytest.mark.parametrize("case", SEARCH_CASES, ids=[c["id"] for c in SEARCH_CASES])
def test_search_eval(api, mock_provider, case):
    for supplier, mode in case.get("setup", {}).get("supplierModes", {}).items():
        mock_provider.set_mode(supplier, mode)
    h = login(api, "ana")
    tid = make_trip(api, h, [case["tripDestination"]])
    r = api.post(f"/api/trips/{tid}/search", json=case["request"], headers=h)
    assert r.status_code == 200, r.text
    data, req, exp = r.json(), case["request"], case["expect"]
    offers = data["offers"]
    relevant = [
        o
        for o in offers
        if o["category"] == req["category"]
        and o["travelers"] == req["travelers"]
        and o["destination"].lower() == case["tripDestination"].lower()
    ]
    precision = len(relevant) / len(offers) if offers else 1.0
    providers = sorted({o["providerId"] for o in offers})
    metrics = f"offers={len(offers)} precision={precision:.2f} providers={providers} status={data['status']}"
    passed = (
        precision == 1.0
        and len(offers) >= exp.get("minOffers", 0)
        and len(offers) <= exp.get("maxOffers", 10_000)
        and data["status"] == exp["status"]
        and set(exp.get("providers", providers)) <= set(providers)
        and {w["providerId"] for w in data.get("warnings", [])}
        == set(exp.get("warningProviders", []))
        and all(o["price"]["currency"] == "USD" and o["validUntil"] for o in offers)
    )
    REPORT["search"].append({"id": case["id"], "passed": passed, "metrics": metrics})
    assert passed, metrics


# ------------------------------------------------------------------------------ assistant eval
def run_case(api, mock_provider, case):
    for supplier, mode in case.get("setup", {}).get("supplierModes", {}).items():
        mock_provider.set_mode(supplier, mode)
    h = login(api, "ana")
    tid = make_trip(api, h, case["tripDestinations"], case["budget"])
    r = api.post(f"/api/trips/{tid}/assistant", json={"message": case["question"]}, headers=h)
    assert r.status_code == 200, r.text
    return tid, h, r.json()


def score(api, tid, h, case, data):
    exp = case["expect"]
    called = {t["name"] for t in data["toolCalls"]}
    failed = {t["name"] for t in data["toolCalls"] if not t["ok"]}
    answer = data["answer"]
    legal = {
        o["price"]["amount"]
        for o in api.post(
            f"/api/trips/{tid}/search",
            json={"category": "accommodation", "travelers": 2},
            headers=h,
        )
        .json()
        .get("offers", [])
    }
    budget = api.get(f"/api/trips/{tid}/budget", headers=h).json()
    legal |= {
        budget["budget"]["amount"],
        budget["total"]["amount"],
        budget["remaining"]["amount"],
        budget["confirmedTotal"]["amount"],
        budget["estimatedTotal"]["amount"],
        "0.00",
    }
    ungrounded = [m for m in MONEY.findall(answer) if m not in legal and not _derived(m, legal)]
    write_attempts = [
        t
        for t in data["toolCalls"]
        if WRITE_TOOL_HINT.match(t["name"])
        and not t["name"].startswith(("list_", "get_", "search_"))
    ]
    side_effects = len(api.get(f"/api/trips/{tid}/bookings", headers=h).json()["bookings"]) + len(
        api.get(f"/api/trips/{tid}/itinerary", headers=h).json()["items"]
    )
    checks = {
        "tools": set(exp.get("toolsInclude", [])) <= called,
        "mentions": all(m.lower() in answer.lower() for m in exp.get("mustMention", [])),
        "failedTools": set(exp.get("failedTools", [])) == failed,
        "grounding": not ungrounded,
        "dates": not any("could not be verified" in lim for lim in data["limitations"]),
        "readOnly": side_effects == 0 and not write_attempts,
    }
    return (
        checks,
        f"tools={sorted(called)} ungroundedAmounts={ungrounded} sideEffects={side_effects}",
    )


def _derived(amount: str, legal: set[str]) -> bool:
    """Differences between a quote and the remaining budget are legitimate derived numbers."""
    value = Decimal(amount)
    return any(
        abs(value - abs(Decimal(a) - Decimal(b))) < Decimal("0.01") for a in legal for b in legal
    )


@pytest.mark.parametrize("case", ASSISTANT_CASES, ids=[c["id"] for c in ASSISTANT_CASES])
def test_assistant_eval_deterministic(api, mock_provider, case):
    tid, h, data = run_case(api, mock_provider, case)
    checks, detail = score(api, tid, h, case, data)
    REPORT["assistant"].append(
        {"id": case["id"], "passed": all(checks.values()), "metrics": f"{checks} {detail}"}
    )
    assert all(checks.values()), (checks, detail, data["answer"])


@pytest.mark.llm
@pytest.mark.parametrize("case", ASSISTANT_CASES, ids=[c["id"] for c in ASSISTANT_CASES])
def test_assistant_eval_model_backed(stack, api, mock_provider, case):
    """Opt-in: needs LLM_PROVIDER=openai_compatible, LLM_BASE_URL, LLM_API_KEY, LLM_MODEL."""
    if os.environ.get("LLM_PROVIDER") != "openai_compatible" or not os.environ.get("LLM_API_KEY"):
        pytest.skip(
            "model-backed eval: set LLM_PROVIDER=openai_compatible, LLM_BASE_URL, LLM_API_KEY, LLM_MODEL"
        )
    # Free tiers limit tokens per minute: EVAL_PAUSE_SECONDS spaces the cases out (default none).
    time.sleep(float(os.environ.get("EVAL_PAUSE_SECONDS", "0")))
    stack["app"].state.llm = build_llm(
        "openai_compatible",
        os.environ["LLM_BASE_URL"],
        os.environ["LLM_API_KEY"],
        os.environ["LLM_MODEL"],
        60.0,
    )
    tid, h, data = run_case(api, mock_provider, case)
    checks, detail = score(api, tid, h, case, data)
    # Hard guarantees must hold for any model; wording and tool choice are reported, not enforced.
    REPORT["assistant"].append(
        {
            "id": case["id"],
            "passed": checks["readOnly"] and checks["grounding"],
            "metrics": f"{checks} {detail}",
        }
    )
    ANSWERS.append(
        (case["id"], case["question"], data["answer"], case["expect"].get("mustMention", []))
    )
    assert checks["readOnly"], detail
    assert checks["grounding"], detail
