"""AC6: verify every file in the distribution zip is hashed, licensed and compliant."""
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT_SUFFIXES = (".md", ".txt", ".py", ".sh", ".toml", ".yaml", ".yml", ".json", ".jsonl", ".php", ".mmd", ".patch", ".log", "")
BINARY_NAMES = ("php-static",)
FORBIDDEN = [
    ("platform_key", re.compile(r"\b(?:" + "cp" + "h_|gh" + "p_|gh" + "o_|github_pat_|sk-" + r")[A-Za-z0-9_]{8,}")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer_header", re.compile(r"Authorization:\s*Bearer\s+[A-Za-z0-9._-]{8,}")),
    ("cn_id_number", re.compile(r"(?<![0-9a-fA-F])\d{17}[0-9Xx](?![0-9a-fA-F])")),
    ("cn_phone", re.compile(r"(?<![0-9a-fA-F])1[3-9]\d{9}(?![0-9a-fA-F])")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
]


BINARY_NAMES = {"php-static"}
BINARY_SUFFIXES = (".whl", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".pyc", ".so", ".dll", ".exe")


def normalized_bytes(rel, data):
    name = rel.split("/")[-1]
    if name not in BINARY_NAMES and not name.lower().endswith(BINARY_SUFFIXES):
        data = data.replace(b"\r\n", b"\n")
    return data


def main():
    if len(sys.argv) < 2:
        print("usage: python tools/check_rights.py dist/harbor-task.zip")
        return 2
    zip_path = Path(sys.argv[1])
    if not zip_path.is_absolute():
        zip_path = ROOT / zip_path
    sbom = json.loads((ROOT / "SBOM.json").read_text(encoding="utf-8"))
    entries = {entry["path"]: entry for entry in sbom["files"]}
    errors = []
    checked = 0
    forbidden_hits = []
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        rels = []
        for name in names:
            rel = name[len("harbor-task/"):] if name.startswith("harbor-task/") else name
            rels.append(rel)
            if rel == "SBOM.json":
                continue
            entry = entries.get(rel)
            if entry is None:
                errors.append("missing_in_sbom: " + rel)
                continue
            data = zf.read(name)
            checked += 1
            if hashlib.sha256(normalized_bytes(rel, data)).hexdigest() != entry.get("sha256"):
                errors.append("sha_mismatch: " + rel)
            if not entry.get("license") or not entry.get("source"):
                errors.append("missing_license_or_source: " + rel)
            base = rel.split("/")[-1]
            if base in BINARY_NAMES or rel.endswith((".whl", ".pyc", ".zip", ".png", ".jpg", ".gif")):
                continue
            if len(data) > 512 * 1024:
                continue
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for label, pattern in FORBIDDEN:
                for match in pattern.findall(text):
                    value = match if isinstance(match, str) else str(match)
                    if label == "email" and (value.endswith("@example.invalid") or "example.com" in value):
                        continue
                    forbidden_hits.append({"file": rel, "kind": label, "sample": value[:60]})
        for rel in entries:
            if rel not in rels:
                errors.append("missing_in_zip: " + rel)
        license_text = zf.read("harbor-task/LICENSE").decode("utf-8") if "harbor-task/LICENSE" in names else ""
        sources_text = zf.read("harbor-task/SOURCES.md").decode("utf-8") if "harbor-task/SOURCES.md" in names else ""
        notice_text = zf.read("harbor-task/NOTICE").decode("utf-8") if "harbor-task/NOTICE" in names else ""
    if "MIT License" not in license_text:
        errors.append("LICENSE is not MIT")
    if "CC BY 4.0" not in sources_text:
        errors.append("SOURCES.md lacks CC BY 4.0")
    ai_allowed = ("AI 模型训练" in sources_text or "AI training" in sources_text) and ("AI training" in notice_text or "AI 训练" in notice_text)
    if not ai_allowed:
        errors.append("AI training/evaluation authorization statement missing")
    if forbidden_hits:
        errors.append("forbidden_real_identifiers: %d" % len(forbidden_hits))
    ok = not errors
    document = {"check": "AC6", "zip": str(zip_path.name), "files_hashed": checked,
                "sbom_files": len(entries), "zip_files": len(names), "invalid": len(errors),
                "errors": errors, "forbidden_hits": forbidden_hits, "ai_train": "allowed" if ai_allowed else "missing",
                "result": "PASS" if ok else "FAIL"}
    out = ROOT / "evidence" / "ac6" / "rights.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if not ok:
        for err in errors:
            print("RIGHTS_ERROR " + err)
        print("RIGHTS_FAIL files_hashed=%d invalid=%d ai_train=%s" % (checked, len(errors), document["ai_train"]))
        return 1
    print("RIGHTS_OK files_hashed=all invalid=0 ai_train=allowed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
