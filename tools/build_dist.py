"""Build dist/harbor-task.zip with a harbor-task/ prefix from the working tree."""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "_grade", "_mutants", "_audit", "dist", "__pycache__", ".pytest_cache"}


BINARY_NAMES = {"php-static"}
BINARY_SUFFIXES = (".whl", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".pyc", ".so", ".dll", ".exe")


def zip_bytes(path):
    data = path.read_bytes()
    if path.name not in BINARY_NAMES and not path.name.lower().endswith(BINARY_SUFFIXES):
        data = data.replace(b"\r\n", b"\n")
    return data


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
            if rel == "evidence/ac6/rights.json":
                continue
            zf.writestr("harbor-task/" + rel, zip_bytes(path))
            count += 1
    print("DIST_OK files=%d bytes=%d path=%s" % (count, target.stat().st_size, target))
    return 0


if __name__ == "__main__":
    sys.exit(main())
