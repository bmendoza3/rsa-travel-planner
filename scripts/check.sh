#!/usr/bin/env bash
# Quality gate. Runs every check it can find; exits non-zero if any runnable check fails.
# Components are detected by their manifest, so the gate grows as the repo grows.
set -uo pipefail
cd "$(dirname "$0")/.."

fail=0
step() { printf '\n==> %s\n' "$1"; }
# run_in <dir> <cmd...>: runs in a subshell but records failure in the parent shell.
run_in() {
  local dir=$1; shift
  ( cd "$dir" && "$@" ) || { echo "FAILED: ($dir) $*"; fail=1; }
}

step "Provider contract unchanged"
run_in contracts/provider shasum -a 256 -c openAPI.json.sha256

python_checks() {
  local dir=$1 label=$2; shift 2
  step "$label: lint";              run_in "$dir" uv run ruff check .
  step "$label: format";            run_in "$dir" uv run ruff format --check .
  step "$label: types";             run_in "$dir" uv run mypy
  step "$label: security (bandit)"; run_in "$dir" uv run bandit -q -r src
  step "$label: dependency audit";  run_in "$dir" uv run pip-audit --skip-editable
  step "$label: tests";             run_in "$dir" uv run pytest -q "$@"
}

if [ -f backend/pyproject.toml ]; then
  step "Database (docker compose)"; run_in . docker compose up -d --wait db
  python_checks backend Backend -m "not llm"
fi
if [ -f mock/pyproject.toml ]; then
  python_checks mock Mock
fi
if [ -f mcp/pyproject.toml ]; then
  python_checks mcp MCP
fi
if [ -f frontend/package.json ]; then
  step "Frontend: typecheck"; run_in frontend npm run --silent typecheck
  step "Frontend: tests";     run_in frontend npm test --silent
fi

step "Secrets scan (whole git history)"
if command -v gitleaks >/dev/null; then
  run_in . gitleaks detect --no-banner --redact
else
  echo "gitleaks not installed - secrets scan skipped (install it before publishing)"
fi

echo
if [ "$fail" -ne 0 ]; then echo "CHECK FAILED"; exit 1; fi
echo "CHECK OK"
