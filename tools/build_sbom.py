"""Generate SBOM.json with sha256, license and source for every shipped file."""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "_grade", "_mutants", "_audit", "dist", "__pycache__", ".pytest_cache",
                ".mypy_cache", ".ruff_cache"}
EXCLUDE_FILES = {"SBOM.json", "evidence/ac6/rights.json"}

WHEEL_LICENSES = {
    "fastapi": "MIT", "starlette": "BSD-3-Clause", "pydantic": "MIT", "pydantic_core": "MIT",
    "annotated_types": "MIT", "typing_extensions": "PSF-2.0", "typing_inspection": "MIT",
    "anyio": "MIT", "idna": "BSD-3-Clause", "sniffio": "MIT", "uvicorn": "BSD-3-Clause",
    "click": "BSD-3-Clause", "h11": "MIT", "sqlalchemy": "MIT", "greenlet": "MIT AND PSF-2.0",
    "psycopg": "LGPL-3.0-only", "psycopg_binary": "LGPL-3.0-only", "httpx": "BSD-3-Clause",
    "httpcore": "BSD-3-Clause", "certifi": "MPL-2.0", "pytest": "MIT", "pluggy": "MIT",
    "iniconfig": "MIT", "packaging": "Apache-2.0 OR BSD-2-Clause", "pymysql": "MIT",
    "cryptography": "Apache-2.0 OR BSD-3-Clause", "cffi": "MIT", "pycparser": "BSD-3-Clause",
}


def walk(root):
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(p in EXCLUDE_DIRS for p in parts[:-1]):
            continue
        if rel in EXCLUDE_FILES or rel.startswith("dist/"):
            continue
        if rel.startswith("reports/test-services/"):
            continue
        yield rel, path


def classify(rel):
    if rel.startswith("environment/wheels/") and rel.endswith(".whl"):
        name = Path(rel).name
        pkg = name.split("-")[0].lower().replace("_", "_")
        key = pkg
        if key not in WHEEL_LICENSES:
            for known in WHEEL_LICENSES:
                if pkg.startswith(known):
                    key = known
                    break
        return {"license": WHEEL_LICENSES.get(key, "upstream wheel license (see SOURCES.md)"),
                "source": "PyPI release wheel: " + name, "author": "upstream PyPI package maintainers",
                "generated_by": "pip download (manylinux2014_x86_64, cp311)"}
    if rel == "environment/legacy/php-static":
        return {"license": "PHP-3.01 AND MIT (static-php-cli build)",
                "source": "https://dl.static-php.dev/static-php-cli/common/php-8.1.34-cli-linux-x86_64.tar.gz",
                "author": "PHP Group; static-php-cli contributors", "generated_by": "unmodified static build"}
    if rel.endswith(".md") or rel.startswith("evidence/") or rel.startswith("plan/") or rel.startswith("docs/"):
        return {"license": "CC-BY-4.0", "source": "original work for order 16794 (this delivery)",
                "author": "AlpineForge delivery", "generated_by": "written for this task"}
    if rel == "environment/app/quayslot/seed_data.json":
        return {"license": "CC-BY-4.0", "source": "original synthetic fixture for order 16794",
                "author": "AlpineForge delivery", "generated_by": "hand-authored deterministic fixture"}
    if rel in ("LICENSE", "NOTICE", "SOURCES.md", "task.toml"):
        return {"license": "CC-BY-4.0" if rel != "task.toml" else "MIT",
                "source": "original work for order 16794", "author": "AlpineForge delivery",
                "generated_by": "written for this task"}
    return {"license": "MIT", "source": "original work for order 16794 (this delivery)",
            "author": "AlpineForge delivery", "generated_by": "written/generated for this task"}


BINARY_NAMES = {"php-static"}
BINARY_SUFFIXES = (".whl", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".pyc", ".so", ".dll", ".exe")


def file_digest(path):
    data = path.read_bytes()
    if path.name not in BINARY_NAMES and not path.name.lower().endswith(BINARY_SUFFIXES):
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def main():
    files = []
    for rel, path in walk(ROOT):
        meta = classify(rel)
        entry = {"path": rel, "sha256": file_digest(path),
                 "bytes": path.stat().st_size}
        entry.update(meta)
        files.append(entry)
    document = {
        "sbom_version": "1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "project": "QuaySlot migration Harbor task environment (order 16794)",
        "ai_training_evaluation_allowed": True,
        "hash_policy": "text files are hashed with CRLF normalized to LF; binary files (wheels, static PHP, images, archives) are hashed raw",
        "license_summary": "Original code MIT; docs/data/evidence CC BY 4.0; third-party components keep upstream licenses",
        "file_count": len(files),
        "files": files,
    }
    (ROOT / "SBOM.json").write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("SBOM_OK files=%d" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
