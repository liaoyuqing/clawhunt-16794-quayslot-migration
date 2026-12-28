"""Shared helpers for the QuaySlot black-box acceptance suite."""
import os
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(os.environ.get("APP_DIR", str(ROOT / "environment" / "app"))).resolve()
if os.environ.get("PG_DSN"):
    PG_DSN = os.environ["PG_DSN"]
else:
    PG_DSN = ("postgresql+psycopg://" + os.environ.get("PG_USER", "quayslot") + ":" + os.environ.get("PG_PASSWORD", "quayslot-demo-pass")
              + "@" + os.environ.get("PG_HOST", "localhost") + ":" + os.environ.get("PG_PORT", "55432") + "/" + os.environ.get("PG_DATABASE", "quayslot"))
LEGACY_URL = os.environ.get("LEGACY_URL", "http://localhost:18080").rstrip("/")
EPOCH = os.environ.get("QUAYSLOT_EPOCH", "2026-01-04T12:00:00+00:00")
SERVICES = {"reservation": 18101, "quota": 18102, "crane": 18103, "cutover": 18104}
TOKENS = {"alpha": "alpha-tenant-token-0001", "beta": "beta-tenant-token-0002"}


def service_url(name):
    return f"http://127.0.0.1:{SERVICES[name]}"


def base_env():
    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(APP_DIR),
        "PG_DSN": PG_DSN,
        "LEGACY_URL": LEGACY_URL,
        "QUAYSLOT_EPOCH": EPOCH,
        "QUAYSLOT_SEED": str(APP_DIR / "quayslot" / "seed_data.json"),
        "PYTHONUNBUFFERED": "1",
    })
    return env


def pg_connect():
    import psycopg
    return psycopg.connect(PG_DSN.replace("postgresql+psycopg://", "postgresql://"), autocommit=True)


def reset_all():
    proc = subprocess.run([sys.executable, "-m", "quayslot.seed", "--reset"], cwd=str(APP_DIR),
                          env=base_env(), capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        raise RuntimeError("seed reset failed: " + proc.stderr[-800:])
    resp = httpx.post(LEGACY_URL + "/legacy/admin/reset", json={}, timeout=15)
    resp.raise_for_status()
    resp = httpx.post(LEGACY_URL + "/legacy/admin/fault", json={"events_fail": 0}, timeout=15)
    resp.raise_for_status()


class Api:
    def __init__(self):
        self.client = httpx.Client(timeout=45.0)

    def call(self, service, method, path, tenant="alpha", token=None, json=None, headers=None):
        h = {}
        if tenant is not None:
            h["X-Tenant-Id"] = tenant
            h["X-Tenant-Token"] = TOKENS[tenant] if token is None else token
        if headers:
            h.update(headers)
        return self.client.request(method, service_url(service) + path, json=json, headers=h)

    def post(self, service, path, **kw):
        return self.call(service, "POST", path, **kw)

    def get(self, service, path, **kw):
        return self.call(service, "GET", path, **kw)


def book(api, request_id, container, window_id="w-a-dry-0105a", cargo="dry", service_date="2026-01-05",
         tenant="alpha"):
    return api.post("reservation", "/reservations", tenant=tenant, json={
        "request_id": request_id, "container_no": container, "cargo_class": cargo,
        "window_id": window_id, "service_date": service_date,
    })


def error_code(resp):
    try:
        return resp.json()["error"]["code"]
    except Exception:
        return None


def ensure_booked(api, request_id, container, window_id="w-a-dry-0105b", cargo="dry",
                  service_date="2026-01-05", tenant="alpha"):
    resp = book(api, request_id, container, window_id=window_id, cargo=cargo, service_date=service_date, tenant=tenant)
    assert resp.status_code == 201, resp.text
    return resp.json()["reservation_id"]
