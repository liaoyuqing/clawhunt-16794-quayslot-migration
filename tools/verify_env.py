"""AC1: three cold starts of the compose stack with a locked fixture digest."""
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, docker_compose, pg_env, run  # noqa: E402

REPORT_DIR = ROOT / "reports" / "ac1"
EVIDENCE = ROOT / "evidence" / "ac1" / "env.json"
HEALTH_URLS = ["http://localhost:18080/health"]
APP_PROBE = ("import json,urllib.request;print(json.dumps([json.loads(urllib.request.urlopen('http://127.0.0.1:%d/health' % p,timeout=3).read()) for p in (8101,8102,8103,8104)]))")


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def wait_health():
    result = {}
    for url in HEALTH_URLS:
        last = ""
        for _ in range(30):
            try:
                with urllib.request.urlopen(url, timeout=3) as resp:
                    result[url] = {"status": resp.status, "body": json.loads(resp.read().decode("utf-8"))}
                    break
            except Exception as exc:  # noqa: BLE001
                last = type(exc).__name__ + ": " + str(exc)[:120]
                time.sleep(0.5)
        else:
            result[url] = {"error": last}
    last = ""
    for _ in range(30):
        code, out = docker_compose(["exec", "-T", "app", "python", "-c", APP_PROBE], timeout=30)
        if code == 0:
            try:
                bodies = json.loads(out.strip().splitlines()[-1])
                result["app:8101-8104"] = {"status": 200, "body": bodies}
                break
            except Exception as exc:  # noqa: BLE001
                last = str(exc)[:120]
        else:
            last = out.strip()[-160:]
        time.sleep(1.0)
    else:
        result["app:8101-8104"] = {"error": last}
    return result


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = ROOT / "environment" / "fixture.sha256"
    locked = lock_path.read_text(encoding="utf-8").strip() if lock_path.exists() else ""
    runs = []
    ok = bool(locked)
    for index in (1, 2, 3):
        docker_compose(["down", "-v", "--remove-orphans"], timeout=300)
        started_at = utc_now()
        t0 = time.time()
        rc, out = docker_compose(["up", "-d", "--wait"], timeout=900,
                                 log_path=REPORT_DIR / ("cold-%d.log" % index))
        seconds = round(time.time() - t0, 2)
        digest = {}
        health = {}
        if rc == 0:
            health = wait_health()
            code, dout = run([sys.executable, str(ROOT / "tools" / "fixture_digest.py")], env=pg_env(), timeout=120,
                             log_path=REPORT_DIR / ("digest-%d.json" % index))
            if code == 0:
                try:
                    digest = json.loads(dout.strip().splitlines()[-1])
                except Exception as exc:  # noqa: BLE001
                    digest = {"error": str(exc)}
        sha = digest.get("sha256", "")
        health_ok = all("status" in v and v["status"] == 200 for v in health.values())
        run_ok = rc == 0 and bool(sha) and health_ok
        ok = ok and run_ok
        runs.append({"run": index, "started_at": started_at, "seconds": seconds, "compose_exit": rc,
                     "sha256": sha, "health": health, "ok": run_ok})
    shas = [r["sha256"] for r in runs]
    same = len(set(shas)) == 1 and all(shas)
    matches_lock = same and shas[0] == locked
    ok = ok and matches_lock
    document = {
        "check": "AC1",
        "generated_at": utc_now(),
        "cold_runs": runs,
        "locked_sha256": locked,
        "all_hashes_equal": same,
        "matches_lock": matches_lock,
        "result": "PASS" if ok else "FAIL",
    }
    EVIDENCE.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if not ok:
        print("ENV_FAIL runs=%d equal=%s locked=%s" % (len(runs), same, matches_lock))
        return 1
    print("ENV_OK cold=3 fixture_sha=locked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
