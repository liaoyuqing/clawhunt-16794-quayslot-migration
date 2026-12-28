"""Shared helpers for the QuaySlot delivery tools."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "environment" / "compose.yaml"
PROJECT = os.environ.get("QUAYSLOT_PROJECT", "quayslot-verify")
EPOCH = os.environ.get("QUAYSLOT_EPOCH", "2026-01-04T12:00:00+00:00")

# Every reference implementation file must contain one of these markers after applying the patch.
REFERENCE_MARKERS = {
    "reservation.py": ("def create_reservation", "def reschedule_reservation", "def cancel_reservation"),
    "quota.py": ("def set_capacity", "def reconcile_quotas"),
    "crane.py": ("def reassign_order", "def create_order"),
    "cutover.py": ("def outbox_relay", "def compensate"),
}


def pg_env(extra=None):
    env = dict(os.environ)
    env.setdefault("PG_HOST", "localhost")
    env.setdefault("PG_PORT", "55432")
    env.setdefault("PG_USER", "quayslot")
    env.setdefault("PG_PASSWORD", "quayslot-demo-pass")
    env.setdefault("PG_DATABASE", "quayslot")
    env.setdefault("LEGACY_URL", "http://localhost:18080")
    env.setdefault("QUAYSLOT_EPOCH", EPOCH)
    env.setdefault("MYSQL_HOST", "127.0.0.1")
    env.setdefault("MYSQL_PORT", "33306")
    env.setdefault("MYSQL_DATABASE", "quayslot_legacy")
    env.setdefault("MYSQL_USER", "quayslot")
    env.setdefault("MYSQL_PASSWORD", "quayslot-demo-pass")
    env.pop("PG_DSN", None)
    if extra:
        env.update(extra)
    return env


def dsn_from_env(env):
    return ("postgresql+psycopg://" + env["PG_USER"] + ":" + env["PG_PASSWORD"] + "@" + env["PG_HOST"]
            + ":" + env["PG_PORT"] + "/" + env["PG_DATABASE"])


def run(cmd, cwd=None, env=None, timeout=1800, log_path=None):
    proc = subprocess.run(cmd, cwd=str(cwd or ROOT), env=env, capture_output=True, text=True, timeout=timeout)
    out = (proc.stdout or "") + (proc.stderr or "")
    if log_path:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        Path(log_path).write_text(out, encoding="utf-8")
    return proc.returncode, out


def docker_compose(args, timeout=900, log_path=None):
    return run(["docker", "compose", "-f", str(COMPOSE), "-p", PROJECT] + args, timeout=timeout, log_path=log_path)


def make_workroot(prefix="quayslot-work-"):
    """Candidate workspaces live OUTSIDE the delivery repository (system temp dir)."""
    return Path(tempfile.mkdtemp(prefix=prefix))


def copy_app(dest):
    dest = Path(dest)
    src = ROOT / "environment" / "app"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    return dest


def _git_free_env():
    env = dict(os.environ)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
        env.pop(key, None)
    return env


def verify_reference_applied(dest):
    """Fail loudly when the skeleton is still in place (git apply can no-op inside a repo)."""
    dest = Path(dest)
    for name, markers in REFERENCE_MARKERS.items():
        path = dest / "quayslot" / name
        if not path.is_file():
            raise RuntimeError("reference verification: missing file " + str(path))
        text = path.read_text(encoding="utf-8")
        if "NOT_IMPLEMENTED" in text:
            raise RuntimeError("reference verification: %s still contains NOT_IMPLEMENTED (patch was not applied)" % name)
        for marker in markers:
            if marker not in text:
                raise RuntimeError("reference verification: %s lacks marker %r" % (name, marker))
    for name in REFERENCE_MARKERS:
        code, out = run([sys.executable, "-m", "py_compile", str(dest / "quayslot" / name)], cwd=dest, timeout=60)
        if code != 0:
            raise RuntimeError("reference verification: py_compile failed for %s: %s" % (name, out[-300:]))


def apply_reference(dest):
    """Apply reference.patch without any git-repository context, then assert the result."""
    dest = Path(dest).resolve()
    patch = ROOT / "solution" / "reference.patch"
    env = _git_free_env()
    env["GIT_CEILING_DIRECTORIES"] = str(dest.parent)
    code, out = run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=dest, env=env, timeout=120)
    if code != 0:
        return code, out
    try:
        verify_reference_applied(dest)
    except RuntimeError as exc:
        return 1, out + "\n" + str(exc)
    return 0, out


def prepare_reference(dest):
    dest = copy_app(dest)
    code, out = apply_reference(dest)
    if code != 0:
        raise RuntimeError("reference.patch failed to apply or did not replace the skeleton: " + out[-800:])
    return dest
