import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from qhelpers import APP_DIR, ROOT, SERVICES, base_env, pg_connect, reset_all


class ServiceManager:
    def __init__(self):
        self.procs = {}
        self.log_dir = ROOT / "reports" / "test-services"
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def start(self, name):
        port = SERVICES[name]
        env = base_env()
        env["PORT"] = str(port)
        log_path = self.log_dir / (name + ".log")
        log = open(log_path, "ab")
        proc = subprocess.Popen([sys.executable, "-m", f"quayslot.{name}"], cwd=str(APP_DIR), env=env,
                                stdout=log, stderr=subprocess.STDOUT)
        self.procs[name] = proc
        deadline = time.time() + 30
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"service {name} exited with code {proc.returncode}; see {log_path}")
            try:
                r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.0)
                if r.status_code == 200:
                    return
            except Exception:
                pass
            time.sleep(0.15)
        raise RuntimeError(f"service {name} did not become healthy on port {port}; see {log_path}")

    def stop(self, name):
        proc = self.procs.pop(name, None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    def restart(self, name):
        self.stop(name)
        self.start(name)

    def start_all(self):
        for name in SERVICES:
            self.start(name)

    def stop_all(self):
        for name in list(self.procs):
            self.stop(name)


@pytest.fixture(scope="session")
def services():
    manager = ServiceManager()
    manager.start_all()
    yield manager
    manager.stop_all()


@pytest.fixture(autouse=True)
def fresh_state(services):
    reset_all()
    yield


@pytest.fixture
def api():
    from qhelpers import Api
    return Api()


@pytest.fixture
def pg():
    conn = pg_connect()
    yield conn
    conn.close()
