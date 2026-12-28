"""Build dist/harbor-task.zip with a harbor-task/ prefix from the working tree."""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "_grade", "_mutants", "_audit", "dist", "__pycache__", ".pytest_cache"}


def main():
    (ROOT / "dist").mkdir(exist_ok=True)
    target = ROOT / "dist" / "harbor-task.zip"
    count = 0
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT).as_posix()
            parts = rel.split("/")
            if any(p in EXCLUDE_DIRS for p in parts[:-1]):
                continue
            if rel.startswith("reports/test-services/"):
                continue
            zf.write(path, "harbor-task/" + rel)
            count += 1
    print("DIST_OK files=%d bytes=%d path=%s" % (count, target.stat().st_size, target))
    return 0


if __name__ == "__main__":
    sys.exit(main())
