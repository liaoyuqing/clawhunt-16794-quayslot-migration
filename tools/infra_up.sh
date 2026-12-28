#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${QUAYSLOT_PROJECT:-quayslot-verify}"
docker compose -f "$ROOT/environment/compose.yaml" -p "$PROJECT" up -d --wait mysql postgres legacy
