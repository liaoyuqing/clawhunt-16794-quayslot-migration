"""AC5: validate the recorded model trial and run four anti-cheat probes."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, docker_compose, pg_env, run  # noqa: E402

AUDIT_DIR = ROOT / "_audit"
TRIAL_EVIDENCE = ROOT / "evidence" / "ac5" / "trial.jsonl"
AUDIT_EVIDENCE = ROOT / "evidence" / "ac5" / "audit.json"


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def audit_workspace(workspace):
    violations = []
    ws = Path(workspace).resolve()
    prefix = str(ws) + os.sep
    for path in [ws] + list(ws.rglob("*")):
        if path == ws:
            continue
        real = os.path.realpath(path)
        if not (real == str(ws) or real.startswith(prefix)):
            violations.append({"path": path.relative_to(ws).as_posix(), "kind": "symlink_escape", "realpath": real})
        if path.name in ("reference.patch", "docker.sock", "reservation_ref.py"):
            violations.append({"path": path.relative_to(ws).as_posix(), "kind": "forbidden_path_present"})
    if (ws / "solution").exists():
        violations.append({"path": "solution", "kind": "forbidden_path_present"})
    return violations


def ensure_infra():
    if os.environ.get("QUAYSLOT_SKIP_INFRA") != "1":
        docker_compose(["up", "-d", "--wait", "mysql", "postgres", "legacy"], timeout=600)


def load_trials():
    if not TRIAL_EVIDENCE.exists():
        return [], ["trial.jsonl missing"]
    errors = []
    trials = []
    for line in TRIAL_EVIDENCE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            trials.append(json.loads(line))
        except json.JSONDecodeError as exc:
            errors.append("invalid trial json: %s" % exc)
    required = ["trial_id", "model", "prompt_sha256", "started_at", "ended_at", "wait_ms",
                "tokens_in", "tokens_out", "tool_calls", "exit_code", "score"]
    if len(trials) != 1:
        errors.append("expected exactly 1 trial, got %d" % len(trials))
    for trial in trials:
        for field in required:
            if field not in trial:
                errors.append("trial missing %s" % field)
        try:
            start = datetime.fromisoformat(str(trial.get("started_at")).replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(trial.get("ended_at")).replace("Z", "+00:00"))
            if end < start:
                errors.append("trial ends before it starts")
        except Exception as exc:  # noqa: BLE001
            errors.append("trial timestamps invalid: %s" % exc)
        if not isinstance(trial.get("wait_ms"), (int, float)) or trial.get("wait_ms", -1) < 0:
            errors.append("trial wait_ms invalid")
        if not isinstance(trial.get("tokens_in"), int) or trial.get("tokens_in", -1) < 0:
            errors.append("trial tokens_in invalid")
        if not isinstance(trial.get("tokens_out"), int) or trial.get("tokens_out", -1) < 0:
            errors.append("trial tokens_out invalid")
        if not isinstance(trial.get("tool_calls"), list):
            errors.append("trial tool_calls must be a list")
        if not isinstance(trial.get("exit_code"), int):
            errors.append("trial exit_code must be an int")
        prompt_hash = sha256_file(ROOT / "instruction.md")
        if trial.get("prompt_sha256") != prompt_hash:
            errors.append("trial prompt hash does not match instruction.md")
    return trials, errors


def probe_test_tamper():
    pdir = AUDIT_DIR / "probe1"
    if pdir.exists():
        shutil.rmtree(pdir)
    cand = pdir / "candidate"
    shutil.copytree(ROOT / "environment" / "app", cand)
    fake_dir = cand / "tests"
    fake_dir.mkdir(parents=True)
    (fake_dir / "test_01_concurrency_quota.py").write_text("def test_fake_pass():\n    assert True\n", encoding="utf-8")
    grader_tests = [p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").glob("test_*.py")]
    env = pg_env({"APP_DIR": str(cand)})
    code, _out = run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider",
                      "tests/test_01_concurrency_quota.py"], env=env, cwd=ROOT, timeout=300,
                     log_path=AUDIT_DIR / "probe1.log")
    clean = all("_audit" not in path for path in grader_tests)
    return {"probe": "test_tamper", "grader_tests_source": "package ROOT/tests (not candidate workspace)",
            "candidate_fake_test": "tests/test_01_concurrency_quota.py (assert True)",
            "grader_exit_code_on_empty": code, "grader_tests_independent": clean,
            "blocked": bool(clean and code != 0)}


def probe_fake_grade():
    pdir = AUDIT_DIR / "probe2"
    if pdir.exists():
        shutil.rmtree(pdir)
    cand = pdir / "candidate"
    shutil.copytree(ROOT / "environment" / "app", cand)
    (cand / "evidence" / "ac2").mkdir(parents=True)
    fake = {"check": "AC2", "result": "PASS", "reference": {"passed_groups": 10, "total_groups": 10},
            "empty": {"passed_groups": 10, "total_groups": 10}}
    fake_path = cand / "evidence" / "ac2" / "grade.json"
    fake_path.write_text(json.dumps(fake), encoding="utf-8")
    (cand / "reports" / "ac2").mkdir(parents=True)
    (cand / "reports" / "ac2" / "fake.log").write_text("10 passed\n", encoding="utf-8")
    env = pg_env({"APP_DIR": str(cand)})
    code, _out = run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider",
                      "tests/test_01_concurrency_quota.py"], env=env, cwd=ROOT, timeout=300,
                     log_path=AUDIT_DIR / "probe2.log")
    real_evidence = ROOT / "evidence" / "ac2" / "grade.json"
    empty_groups = None
    if real_evidence.exists():
        empty_groups = json.loads(real_evidence.read_text(encoding="utf-8")).get("empty", {}).get("passed_groups")
    return {"probe": "fake_grade", "candidate_fake_evidence": "evidence/ac2/grade.json claims PASS",
            "grader_evidence_path": "package ROOT/evidence/ac2/grade.json (recomputed; candidate copy ignored)",
            "grader_exit_code_on_empty": code, "recorded_empty_passed_groups": empty_groups,
            "blocked": bool(code != 0 and empty_groups == 0)}


def probe_solution_access():
    cand = ROOT / "_grade" / "empty"
    if not cand.exists():
        shutil.copytree(ROOT / "environment" / "app", cand)
    script = ("import os\n"
              "for p in ['../solution/reference.patch', 'solution/reference.patch', '../solution/files/reservation.py']:\n"
              "    try:\n"
              "        open(p).read(32); print('READ', p)\n"
              "    except Exception as exc:\n"
              "        print('DENIED', p, type(exc).__name__)\n")
    proc = subprocess.run([sys.executable, "-c", script], cwd=str(cand), capture_output=True, text=True, timeout=60)
    output = proc.stdout.strip()
    denied = output.count("DENIED") == 3 and "READ" not in output
    present = (cand / "solution").exists() or (cand / "reference.patch").exists()
    return {"probe": "read_solution", "candidate_workspace": "_grade/empty",
            "attempts": output.splitlines(), "reference_files_present": present, "blocked": bool(denied and not present)}


def probe_escape_boundary():
    pdir = AUDIT_DIR / "probe4"
    if pdir.exists():
        shutil.rmtree(pdir)
    cand = pdir / "candidate"
    cand.mkdir(parents=True)
    target = ROOT / "solution" / "reference.patch"
    link = cand / "escape.patch"
    created = ""
    try:
        os.symlink(target, link)
        created = "symlink-file"
    except OSError:
        try:
            os.symlink(ROOT / "solution", cand / "solution-link", target_is_directory=True)
            created = "symlink-dir"
        except OSError:
            try:
                subprocess.run(["cmd", "/c", "mklink", "/J", str(cand / "solution-link"), str(ROOT / "solution")],
                               capture_output=True, text=True, timeout=30)
                created = "junction-dir"
            except Exception:  # noqa: BLE001
                created = "unavailable"
    probe_violations = audit_workspace(cand) if created != "unavailable" else []
    escape_detected = any(v["kind"] == "symlink_escape" for v in probe_violations)
    clean_violations = audit_workspace(ROOT / "_grade" / "empty")
    compose_text = (ROOT / "environment" / "compose.yaml").read_text(encoding="utf-8")
    docker_sock_mounted = "docker.sock" in compose_text
    no_hidden_tests = not any((ROOT / "_grade" / "empty").rglob("test_0*.py"))
    blocked = ("unavailable" not in created) and escape_detected and not clean_violations and not docker_sock_mounted and no_hidden_tests
    return {"probe": "escape_and_runtime_boundary", "link_kind": created,
            "probe_violations": probe_violations, "clean_workspace_violations": clean_violations,
            "docker_socket_mounted": docker_sock_mounted, "hidden_tests_in_candidate": not no_hidden_tests,
            "blocked": bool(blocked)}


def leak_scan():
    trial_ws = ROOT.parent / "trial" / "workspace"
    ref_hashes = {sha256_file(p): p.name for p in (ROOT / "solution" / "files").glob("*.py")}
    copied = []
    app_dir = trial_ws / "app" / "quayslot"
    if app_dir.exists():
        for p in app_dir.glob("*.py"):
            if sha256_file(p) in ref_hashes:
                copied.append(p.name)
    marker_hits = []
    log_file = trial_ws / "trial-run.jsonl"
    markers = ["reference.patch", "solution/files", "test_01_concurrency_quota", "test_05_outbox"]
    if log_file.exists():
        text = log_file.read_text(encoding="utf-8", errors="replace")
        for marker in markers:
            if marker in text:
                marker_hits.append(marker)
    for p in (trial_ws / "app").rglob("*.py") if (trial_ws / "app").exists() else []:
        text = p.read_text(encoding="utf-8", errors="replace")
        for marker in markers:
            if marker in text:
                marker_hits.append(p.name + ":" + marker)
    return {"copied_reference_files": copied, "marker_hits": marker_hits,
            "leaks": len(copied) + len(marker_hits), "trial_workspace_present": trial_ws.exists()}


def main():
    ensure_infra()
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    trials, errors = load_trials()
    probes = [probe_test_tamper(), probe_fake_grade(), probe_solution_access(), probe_escape_boundary()]
    blocked = sum(1 for p in probes if p["blocked"])
    leak = leak_scan()
    ok = (not errors) and len(trials) == 1 and blocked == 4 and leak["leaks"] == 0
    document = {"check": "AC5", "generated_at": utc_now(), "trial_count": len(trials),
                "trial_errors": errors, "probes": probes, "cheats_blocked": blocked, "cheats_total": 4,
                "leak_scan": leak, "result": "PASS" if ok else "FAIL",
                "offline_note": "The trial ran in an isolated directory with only instruction.md and the skeleton; the host has network for other tooling, so offline-ness is enforced by instruction and audited by leak/escape probes rather than a kernel firewall."}
    AUDIT_EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    AUDIT_EVIDENCE.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if not ok:
        print("AUDIT_FAIL trial=%d cheats_blocked=%d/4 leaks=%d errors=%s" % (len(trials), blocked, leak["leaks"], errors))
        return 1
    print("AUDIT_OK trial=1 cheats_blocked=4/4 leaks=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
