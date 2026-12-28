#!/usr/bin/env bash
# Apply the reference implementation to the task workspace (default /app).
set -euo pipefail
APP_DIR="${APP_DIR:-/app}"
PATCH="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/reference.patch}"
cd "$APP_DIR"
git apply --whitespace=nowarn "$PATCH"
echo "REFERENCE_APPLIED app_dir=$APP_DIR patch=$PATCH"
