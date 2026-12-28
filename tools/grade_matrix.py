"""AC2: ten-group black-box grading for the reference solution and the empty skeleton."""
import json
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, copy_app, make_workroot, pg_env, prepare_reference, run  # noqa: E402

TESTS = ROOT / "tests"
REPORT_DIR = ROOT / "reports" / "ac2"
EVIDENCE = ROOT / "evidence" / "ac2" / "grade.json"


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_counts(output):
    counts = {}
    for key in ("passed", "failed", "error", "errors", "skipped"):
        m = re.findall(r"(\d+) " + key + r"\b", output)
        if m:
            counts[key] = sum(int(x) for x in m)
    return counts


def grade_candidate(name, workspace):
    env = pg_env({"APP_DIR": str(workspace)})
    groups = []
    for test_file in sorted(TESTS.glob("test_*.py")):
        t0 = time.time()
        log_path = REPORT_DIR / ("%s-%s.log" % (name, test_file.stem))
        code, output = run([sys.executable, "-m", "pytest", "-v", "-rA", "--tb=short", "-p", "no:cacheprovider",
                            str(test_file)], env=env, cwd=ROOT, timeout=600, log_path=log_path)
        counts = parse_counts(output)
        groups.append({"group": test_file.stem, "file": "tests/" + test_file.name, "exit_code": code,
                       "passed": counts.get("passed", 0), "failed": counts.get("failed", 0),
                       "errors": counts.get("error", 0) + counts.get("errors", 0),
                       "passed_group": code == 0, "seconds": round(time.time() - t0, 2),
                       "log": str(log_path.relative_to(ROOT)).replace("\\", "/")})
    passed = sum(1 for g in groups if g["passed_group"])
    return {"candidate": name, "workspace_basename": Path(workspace).name, "groups": groups,
            "passed_groups": passed, "total_groups": len(groups)}


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    workroot = make_workroot("quayslot-grade-")
    try:
        reference_ws = prepare_reference(workroot / "reference")
        empty_ws = copy_app(workroot / "empty")
        reference = grade_candidate("reference", reference_ws)
        empty = grade_candidate("empty", empty_ws)
        ref_all = reference["passed_groups"] == reference["total_groups"] == 10
        empty_none = empty["passed_groups"] == 0
        document = {
            "check": "AC2",
            "generated_at": utc_now(),
            "reference": reference,
            "empty": empty,
            "reference_patch_applied": True,
            "reference_verification": "post-apply markers present and no NOT_IMPLEMENTED in the four modules; py_compile ok",
            "workspace_location": "system temp directory outside the delivery repository (tempfile.mkdtemp)",
            "result": "PASS" if (ref_all and empty_none) else "FAIL",
            "expected": {"reference": "10/10 PASS", "empty": "0/10 FAIL"},
        }
        EVIDENCE.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        print("REFERENCE %d/%d %s" % (reference["passed_groups"], reference["total_groups"],
                                      "PASS" if ref_all else "FAIL"))
        print("EMPTY %d/%d %s" % (empty["passed_groups"], empty["total_groups"],
                                  "FAIL" if empty_none else "PASS"))
        return 0 if (ref_all and empty_none) else 1
    finally:
        shutil.rmtree(workroot, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
