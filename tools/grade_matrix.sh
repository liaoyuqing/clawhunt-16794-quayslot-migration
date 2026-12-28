#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bash "$ROOT/tools/infra_up.sh"
exec python "$ROOT/tools/grade_matrix.py" "$@"
