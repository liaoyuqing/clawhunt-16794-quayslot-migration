"""Shared HTTP, auth, idempotency and outbox helpers."""
import hashlib
import json
import uuid
from datetime import datetime, timezone

from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .config import now_utc


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str = ""):
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def create_app(name: str) -> FastAPI:
    app = FastAPI(title=f"quayslot-{name}", version="1.0.0")

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.message}})

    @app.get("/health")
    def health():
        return {"status": "ok", "service": name}

    return app


def require_fields(payload, fields):
    if not isinstance(payload, dict):
        raise ApiError(400, "INVALID_BODY", "request body must be a JSON object")
    missing = [f for f in fields if payload.get(f) in (None, "")]
    if missing:
        raise ApiError(400, "MISSING_FIELD", "missing fields: " + ",".join(missing))


def fingerprint(op: str, *parts) -> str:
    raw = json.dumps([op] + [str(p) for p in parts], separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def auth_tenant(conn, tenant_header, token_header) -> str:
    if not tenant_header or not token_header:
        raise ApiError(401, "UNAUTHORIZED", "missing tenant credentials")
    row = conn.execute(
        text("SELECT tenant_id FROM tenants WHERE tenant_id = :t AND token = :k"),
        {"t": tenant_header, "k": token_header},
    ).first()
    if row is None:
        raise ApiError(401, "UNAUTHORIZED", "invalid tenant credentials")
    return row[0]


def idem_lookup(conn, request_id: str, op: str, fp: str):
    row = conn.execute(
        text("SELECT op, fingerprint, status_code, response_json FROM idempotency WHERE request_id = :r"),
        {"r": request_id},
    ).mappings().first()
    if row is None:
        return None
    if row["op"] != op or row["fingerprint"] != fp:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "request_id was already used with a different operation or payload")
    return {"status_code": int(row["status_code"]), "body": row["response_json"]}


def idem_store(conn, request_id, tenant_id, op, fp, status_code, body, now=None):
    conn.execute(
        text("INSERT INTO idempotency(request_id, tenant_id, op, fingerprint, status_code, response_json, created_at) "
             "VALUES (:r, :t, :op, :fp, :sc, CAST(:body AS jsonb), :now)"),
        {"r": request_id, "t": tenant_id, "op": op, "fp": fp, "sc": status_code,
         "body": json.dumps(body, ensure_ascii=False), "now": now or now_utc()},
    )


def emit_outbox(conn, tenant_id, op, payload, request_id, event_id=None, now=None):
    event_id = event_id or ("evt-" + uuid.uuid4().hex)
    conn.execute(
        text("INSERT INTO outbox(event_id, tenant_id, op, payload, request_id, status, created_at) "
             "VALUES (:e, :t, :op, CAST(:p AS jsonb), :r, 'pending', :now) ON CONFLICT (event_id) DO NOTHING"),
        {"e": event_id, "t": tenant_id, "op": op, "p": json.dumps(payload, ensure_ascii=False),
         "r": request_id, "now": now or now_utc()},
    )
    return event_id


def get_phase(conn) -> str:
    row = conn.execute(text("SELECT phase FROM cutover_state WHERE id = 1")).first()
    return row[0] if row is not None else "dual"


def iso(dt):
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(dt)
