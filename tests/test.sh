#!/usr/bin/env bash
# Unified grading entry point. Host mode: starts Docker infra, then runs pytest.
# Grader-container mode: set QUAYSLOT_SKIP_INFRA=1 and PG_* / LEGACY_URL env vars.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export APP_DIR="${APP_DIR:-$ROOT/environment/app}"
export PG_HOST="${PG_HOST:-localhost}"
export PG_PORT="${PG_PORT:-55432}"
export PG_USER="${PG_USER:-quayslot}"
export PG_PASSWORD="${PG_PASSWORD:-quayslot-demo-pass}"
export PG_DATABASE="${PG_DATABASE:-quayslot}"
export LEGACY_URL="${LEGACY_URL:-http://localhost:18080}"
export QUAYSLOT_EPOCH="${QUAYSLOT_EPOCH:-2026-01-04T12:00:00+00:00}"
if [ "${QUAYSLOT_SKIP_INFRA:-0}" != "1" ]; then
  bash "$ROOT/tools/infra_up.sh"
fi
cd "$ROOT"
exec python -m pytest tests -q "$@"
