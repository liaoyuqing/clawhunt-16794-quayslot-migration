"""AC4: validate milestones, dependency graph and checkpoint evidence."""
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED = ["id", "title", "started_at", "ended_at", "wait_seconds", "tokens_in", "tokens_out",
            "exit_code", "artifacts", "depends_on"]
EXPECTED_IDS = ["M0", "M1", "M2", "M3", "M4", "M5"]
REQUIRED_EDGES = {("M0", "M1"), ("M1", "M2"), ("M2", "M3"), ("M3", "M4"), ("M4", "M5"), ("M1", "M3")}


BINARY_NAMES = {"php-static"}
BINARY_SUFFIXES = (".whl", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".pyc", ".so", ".dll", ".exe")


def normalized_bytes(path):
    """Text artifacts are hashed with CRLF normalized to LF so LF clones verify identically."""
    data = path.read_bytes()
    if path.name not in BINARY_NAMES and not path.name.lower().endswith(BINARY_SUFFIXES):
        data = data.replace(b"\r\n", b"\n")
    return data


def file_digest(path):
    return hashlib.sha256(normalized_bytes(path)).hexdigest()


def parse_ts(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must include a UTC offset")
    return dt


def main():
    plan_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "plan"
    if not plan_dir.is_absolute():
        plan_dir = ROOT / plan_dir
    errors = []
    checkpoints = []
    cp_file = plan_dir / "checkpoints.jsonl"
    if not cp_file.exists():
        errors.append("checkpoints.jsonl missing")
    else:
        for line_no, line in enumerate(cp_file.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                checkpoints.append(json.loads(line))
            except json.JSONDecodeError as exc:
                errors.append("line %d: invalid JSON: %s" % (line_no, exc))
    ids = [c.get("id") for c in checkpoints]
    if ids != EXPECTED_IDS:
        errors.append("checkpoint ids must be %s, got %s" % (EXPECTED_IDS, ids))
    timed = 0
    nodes = {}
    for cp in checkpoints:
        cid = cp.get("id", "?")
        for field in REQUIRED:
            if field not in cp:
                errors.append("%s missing field %s" % (cid, field))
        if any(field not in cp for field in REQUIRED):
            continue
        try:
            started = parse_ts(cp["started_at"])
            ended = parse_ts(cp["ended_at"])
            if ended < started:
                errors.append("%s ends before it starts" % cid)
            if not isinstance(cp["wait_seconds"], (int, float)) or cp["wait_seconds"] < 0:
                errors.append("%s invalid wait_seconds" % cid)
            if not isinstance(cp["tokens_in"], int) or cp["tokens_in"] < 0:
                errors.append("%s invalid tokens_in" % cid)
            if not isinstance(cp["tokens_out"], int) or cp["tokens_out"] < 0:
                errors.append("%s invalid tokens_out" % cid)
            if not isinstance(cp["exit_code"], int):
                errors.append("%s invalid exit_code" % cid)
            timed += 1
        except Exception as exc:  # noqa: BLE001
            errors.append("%s time validation: %s" % (cid, exc))
        for artifact in cp["artifacts"]:
            rel = artifact.get("path", "")
            path = ROOT / rel
            if not path.is_file():
                errors.append("%s artifact missing: %s" % (cid, rel))
                continue
            digest = file_digest(path)
            if digest != artifact.get("sha256"):
                errors.append("%s artifact hash drift: %s" % (cid, rel))
        nodes[cid] = list(cp["depends_on"])
    edges = set()
    for cid, deps in nodes.items():
        for dep in deps:
            if dep not in nodes:
                errors.append("%s depends on unknown %s" % (cid, dep))
            edges.add((dep, cid))
    for edge in REQUIRED_EDGES:
        if edge not in edges:
            errors.append("required edge missing: %s -> %s" % edge)
    # cycle detection (DFS colouring)
    color = {node: 0 for node in nodes}
    cycles = []

    def visit(node, stack):
        color[node] = 1
        for dep in nodes.get(node, []):
            if dep not in nodes:
                continue
            if color[dep] == 1:
                cycles.append(stack + [node, dep])
            elif color[dep] == 0:
                visit(dep, stack + [node])
        color[node] = 2

    for node in nodes:
        if color[node] == 0:
            visit(node, [])
    if cycles:
        errors.append("dependency cycle detected: %s" % cycles[0])
    graph_file = plan_dir / "graph.mmd"
    graph_edges = set()
    if not graph_file.exists():
        errors.append("graph.mmd missing")
    else:
        for raw in graph_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if "-->" in line and not line.startswith("%%"):
                left, right = line.split("-->", 1)
                left = left.split("[")[0].strip()
                right = right.split("[")[0].strip()
                graph_edges.add((left, right))
        for edge in REQUIRED_EDGES:
            if edge not in graph_edges:
                errors.append("graph.mmd missing edge %s -> %s" % edge)
    md_file = plan_dir / "milestones.md"
    if not md_file.exists():
        errors.append("milestones.md missing")
    ok = not errors
    document = {
        "check": "AC4",
        "checkpoints": len(checkpoints),
        "expected": len(EXPECTED_IDS),
        "timed": timed,
        "cycles": len(cycles),
        "edges": sorted([list(e) for e in edges]),
        "graph_edges": sorted([list(e) for e in graph_edges]),
        "errors": errors,
        "result": "PASS" if ok else "FAIL",
    }
    out_dir = ROOT / "evidence" / "ac4"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "plan.json").write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    if not ok:
        for err in errors:
            print("PLAN_ERROR " + err)
        print("PLAN_FAIL checkpoints=%d/%d cycles=%d timed=%d" % (len(checkpoints), len(EXPECTED_IDS), len(cycles), timed))
        return 1
    print("PLAN_OK checkpoints=%d/%d cycles=%d timed=%d" % (len(checkpoints), len(EXPECTED_IDS), len(cycles), timed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
