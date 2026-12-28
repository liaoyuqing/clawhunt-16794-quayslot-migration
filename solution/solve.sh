#!/usr/bin/env bash
# Apply the reference implementation to the task workspace (default /app).
set -euo pipefail
APP_DIR="${APP_DIR:-/app}"
PATCH="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/reference.patch}"
cd "$APP_DIR"
# Clear any inherited git repository context: inside a repo subdirectory git apply resolves
# patch paths against the repository root and can silently skip files. Run as a plain patch.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_PREFIX
GIT_CEILING_DIRECTORIES="$(dirname "$APP_DIR")" git apply --whitespace=nowarn "$PATCH"
# Never trust git apply's exit code alone: verify the skeleton was actually replaced.
for f in reservation.py quota.py crane.py cutover.py; do
  if grep -q "NOT_IMPLEMENTED" "$APP_DIR/quayslot/$f"; then
    echo "REFERENCE_APPLY_FAILED: quayslot/$f still contains NOT_IMPLEMENTED" >&2
    exit 1
  fi
done
echo "REFERENCE_APPLIED app_dir=$APP_DIR patch=$PATCH"
