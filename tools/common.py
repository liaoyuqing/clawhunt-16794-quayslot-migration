"""Shared helpers for the QuaySlot delivery tools."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "environment" / "compose.yaml"
PROJECT = os.environ.get("QUAYSLOT_PROJECT", "quayslot-verify")
EPOCH = os.environ.get("QUAYSLOT_EPOCH", "2026-01-04T12:00:00+00:00")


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


def copy_app(dest):
    import shutil
    src = ROOT / "environment" / "app"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    return dest


def apply_reference(dest):
    patch = ROOT / "solution" / "reference.patch"
    code, out = run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=dest, timeout=120)
    return code, out


def prepare_reference(dest):
    copy_app(dest)
    code, out = apply_reference(dest)
    if code != 0:
        raise RuntimeError("reference.patch failed to apply: " + out[-600:])
    return dest
