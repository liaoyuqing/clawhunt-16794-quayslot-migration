"""AC3: run every single-point mutant against its behaviour-relevant groups."""
import difflib
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, make_workroot, pg_env, prepare_reference, run  # noqa: E402
from mutants import MUTANTS  # noqa: E402

REPORT_DIR = ROOT / "reports" / "ac3"
EVIDENCE = ROOT / "evidence" / "ac3" / "mutants.json"
DIFF_DIR = ROOT / "evidence" / "ac3" / "diffs"


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    DIFF_DIR.mkdir(parents=True, exist_ok=True)
    workroot = make_workroot("quayslot-mutants-")
    base = workroot / "reference"
    prepare_reference(base)
    results = []
    for mutant in MUTANTS:
        workspace = workroot / mutant["id"]
        if workspace.exists():
            shutil.rmtree(workspace)
        shutil.copytree(base, workspace)
        target = workspace / mutant["file"]
        original = target.read_text(encoding="utf-8")
        occurrences = original.count(mutant["old"])
        record = {"id": mutant["id"], "file": mutant["file"], "description": mutant["desc"],
                  "groups": ["tests/" + g for g in mutant["groups"]], "occurrences": occurrences}
        if occurrences != 1:
            record.update({"result": "INVALID_PATCH", "reason": "old text occurrences=%d" % occurrences})
            results.append(record)
            continue
        mutated = original.replace(mutant["old"], mutant["new"], 1)
        target.write_text(mutated, encoding="utf-8")
        diff = "".join(difflib.unified_diff(original.splitlines(keepends=True), mutated.splitlines(keepends=True),
                                             fromfile="a/" + mutant["file"], tofile="b/" + mutant["file"]))
        diff_path = DIFF_DIR / (mutant["id"] + ".patch")
        diff_path.write_text(diff, encoding="utf-8")
        record["diff"] = str(diff_path.relative_to(ROOT)).replace("\\", "/")
        compile_code, compile_out = run([sys.executable, "-m", "py_compile", str(target)], cwd=workspace, timeout=60)
        if compile_code != 0:
            record.update({"result": "BASELINE_INVALID", "reason": compile_out[-300:]})
            results.append(record)
            continue
        env = pg_env({"APP_DIR": str(workspace)})
        t0 = time.time()
        log_path = REPORT_DIR / (mutant["id"] + ".log")
        test_args = ["tests/" + g for g in mutant["groups"]]
        try:
            code, output = run([sys.executable, "-m", "pytest", "-v", "-rA", "--tb=no", "-p", "no:cacheprovider"] + test_args,
                               env=env, cwd=ROOT, timeout=420, log_path=log_path)
        except Exception as exc:  # noqa: BLE001
            record.update({"result": "TIMEOUT", "reason": type(exc).__name__, "seconds": round(time.time() - t0, 2)})
            results.append(record)
            continue
        failed_tests = [line.split(" ", 1)[1].split(" ", 1)[0] for line in output.splitlines() if line.startswith("FAILED ")]
        record.update({"seconds": round(time.time() - t0, 2), "exit_code": code, "log": str(log_path.relative_to(ROOT)).replace("\\", "/"),
                       "failed_tests": failed_tests,
                       "result": "KILLED" if code != 0 else "SURVIVED"})
        results.append(record)
        print("%s %s (%s)" % (mutant["id"], record["result"], mutant["desc"]), flush=True)
    total = len(results)
    killed = sum(1 for r in results if r["result"] == "KILLED")
    survived = sum(1 for r in results if r["result"] == "SURVIVED")
    invalid = sum(1 for r in results if r["result"] in ("INVALID_PATCH", "BASELINE_INVALID"))
    timeouts = sum(1 for r in results if r["result"] == "TIMEOUT")
    document = {
        "check": "AC3", "generated_at": utc_now(), "total": total, "killed": killed,
        "workspace_location": "system temp directory outside the delivery repository (tempfile.mkdtemp)",
        "survived": survived, "baseline_invalid": invalid, "timeouts": timeouts,
        "result": "PASS" if (killed == total and total == 24 and survived == 0) else "FAIL",
        "method": "Each mutant is one textual semantic change applied to a clean reference workspace; it is py_compile checked, then the behaviour-relevant pytest groups run against freshly launched services with deterministic fixture resets.",
        "mutants": results,
    }
    EVIDENCE.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    shutil.rmtree(workroot, ignore_errors=True)
    print("BASELINE_INVALID %d TIMEOUTS %d" % (invalid, timeouts))
    print("MUTANTS %d KILLED %d SURVIVED %d" % (total, killed, survived))
    return 0 if (killed == total and total == 24 and survived == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
