#!/usr/bin/env bash
# Quality gate. Runs every check it can find; fails if any runnable check fails.
# Stack-specific checks are added as components appear (see CLAUDE.md).
set -uo pipefail
cd "$(dirname "$0")/.."

fail=0
step() { printf '\n==> %s\n' "$1"; }
run()  { "$@" || { echo "FAILED: $*"; fail=1; }; }

step "Provider contract unchanged"
( cd contracts/provider && run shasum -a 256 -c openAPI.json.sha256 )

# Backend (Python/uv) — enabled once backend/pyproject.toml exists
if [ -f backend/pyproject.toml ]; then
  step "Backend: lint"; ( cd backend && run uv run ruff check . )
  step "Backend: types"; ( cd backend && run uv run mypy . )
  step "Backend: security (bandit)"; ( cd backend && run uv run bandit -q -r src )
  step "Backend: dependency audit"; ( cd backend && run uv run pip-audit )
  step "Backend: tests (deterministic)"; ( cd backend && run uv run pytest -m "not llm" )
else
  echo "(backend not present yet — skipped)"
fi

# Provider mock
if [ -f mock/pyproject.toml ]; then
  step "Mock: lint"; ( cd mock && run uv run ruff check . )
  step "Mock: types"; ( cd mock && run uv run mypy )
  step "Mock: security (bandit)"; ( cd mock && run uv run bandit -q -r src )
  step "Mock: dependency audit"; ( cd mock && run uv run pip-audit )
  step "Mock: tests (incl. contract conformance)"; ( cd mock && run uv run pytest -q )
fi

# Frontend
if [ -f frontend/package.json ]; then
  step "Frontend: typecheck+test"; ( cd frontend && run npm run --silent typecheck && run npm test --silent )
fi

step "Secrets scan"
if command -v gitleaks >/dev/null; then run gitleaks detect --no-banner --redact; else echo "(gitleaks not installed — skipped; install for full gate)"; fi

echo
if [ "$fail" -ne 0 ]; then echo "CHECK FAILED"; exit 1; fi
echo "CHECK OK"
