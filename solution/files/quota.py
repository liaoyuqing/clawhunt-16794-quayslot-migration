"""Quota service: quota snapshots, capacity changes and drift repair."""
from fastapi import Body, Header
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .common import ApiError, auth_tenant, create_app, fingerprint, idem_lookup, idem_store, require_fields
from .config import now_utc
from .db import get_engine

app = create_app("quota")


def _quota_row(conn, tenant_id, window_id):
    row = conn.execute(
        text("SELECT q.window_id, q.tenant_id, q.capacity, q.remaining, w.service_date, w.window_start, w.window_end, w.cutoff_minutes "
             "FROM quota q JOIN windows w ON w.window_id = q.window_id WHERE q.window_id = :w AND q.tenant_id = :t"),
        {"w": window_id, "t": tenant_id},
    ).mappings().first()
    if row is None:
        raise ApiError(404, "WINDOW_NOT_FOUND", "quota window does not exist for this tenant")
    return row


@app.get("/quotas")
def list_quotas(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        rows = conn.execute(
            text("SELECT q.window_id, q.capacity, q.remaining, w.service_date, w.window_start, w.window_end, w.cutoff_minutes, "
                 "(SELECT count(*) FROM reservations r WHERE r.window_id = q.window_id AND r.tenant_id = q.tenant_id AND r.status = 'active') AS active "
                 "FROM quota q JOIN windows w ON w.window_id = q.window_id WHERE q.tenant_id = :t ORDER BY q.window_id"),
            {"t": tenant_id},
        ).mappings().all()
        return {"tenant_id": tenant_id, "quotas": [
            {"window_id": r["window_id"], "capacity": int(r["capacity"]), "remaining": int(r["remaining"]),
             "active": int(r["active"]), "service_date": str(r["service_date"])} for r in rows
        ]}


@app.get("/quotas/{window_id}")
def get_quota(window_id: str, x_tenant_id: str | None = Header(default=None),
              x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        row = _quota_row(conn, tenant_id, window_id)
        active = conn.execute(
            text("SELECT count(*) FROM reservations WHERE window_id = :w AND tenant_id = :t AND status = 'active'"),
            {"w": window_id, "t": tenant_id},
        ).scalar()
        return {"window_id": window_id, "tenant_id": tenant_id, "capacity": int(row["capacity"]),
                "remaining": int(row["remaining"]), "active": int(active)}


@app.post("/quotas/{window_id}/capacity")
def set_capacity(window_id: str, payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id", "capacity"])
    request_id = str(payload["request_id"])
    try:
        capacity = int(payload["capacity"])
    except (TypeError, ValueError):
        raise ApiError(400, "INVALID_CAPACITY", "capacity must be an integer")
    if capacity < 0:
        raise ApiError(400, "INVALID_CAPACITY", "capacity must not be negative")
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("capacity", tenant_id, window_id, capacity)
        hit = idem_lookup(conn, request_id, "capacity", fp)
        if hit is not None:
            return JSONResponse(status_code=hit["status_code"], content=dict(hit["body"], replayed=True))
        row = conn.execute(
            text("SELECT capacity, remaining FROM quota WHERE window_id = :w AND tenant_id = :t FOR UPDATE"),
            {"w": window_id, "t": tenant_id},
        ).mappings().first()
        if row is None:
            raise ApiError(404, "WINDOW_NOT_FOUND", "quota window does not exist for this tenant")
        active = conn.execute(
            text("SELECT count(*) FROM reservations WHERE window_id = :w AND tenant_id = :t AND status = 'active'"),
            {"w": window_id, "t": tenant_id},
        ).scalar()
        if capacity < int(active):
            raise ApiError(409, "CAPACITY_BELOW_ACTIVE", "capacity cannot be lower than active reservations")
        now = now_utc()
        conn.execute(
            text("UPDATE quota SET capacity = :c, remaining = :r WHERE window_id = :w AND tenant_id = :t"),
            {"c": capacity, "r": capacity - int(active), "w": window_id, "t": tenant_id},
        )
        body = {"window_id": window_id, "capacity": capacity, "remaining": capacity - int(active),
                "active": int(active), "request_id": request_id}
        idem_store(conn, request_id, tenant_id, "capacity", fp, 200, body, now)
        return body


@app.post("/quotas/reconcile")
def reconcile_quotas(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                     x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id"])
    request_id = str(payload["request_id"])
    window_id = payload.get("window_id")
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("reconcile", tenant_id, window_id or "*")
        hit = idem_lookup(conn, request_id, "reconcile", fp)
        if hit is not None:
            return JSONResponse(status_code=hit["status_code"], content=dict(hit["body"], replayed=True))
        sql = ("SELECT window_id, capacity, remaining FROM quota WHERE tenant_id = :t")
        params = {"t": tenant_id}
        if window_id:
            sql += " AND window_id = :w"
            params["w"] = window_id
        sql += " ORDER BY window_id FOR UPDATE"
        rows = conn.execute(text(sql), params).mappings().all()
        checked = 0
        repaired = 0
        detail = []
        for row in rows:
            checked += 1
            active = conn.execute(
                text("SELECT count(*) FROM reservations WHERE window_id = :w AND tenant_id = :t AND status = 'active'"),
                {"w": row["window_id"], "t": tenant_id},
            ).scalar()
            expected = int(row["capacity"]) - int(active)
            if expected != int(row["remaining"]):
                repaired += 1
                detail.append({"window_id": row["window_id"], "before": int(row["remaining"]),
                               "after": expected, "active": int(active)})
                conn.execute(
                    text("UPDATE quota SET remaining = :r WHERE window_id = :w AND tenant_id = :t"),
                    {"r": expected, "w": row["window_id"], "t": tenant_id},
                )
        now = now_utc()
        body = {"checked": checked, "repaired": repaired, "windows": detail, "request_id": request_id}
        idem_store(conn, request_id, tenant_id, "reconcile", fp, 200, body, now)
        return body


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8102")), log_level="warning")


if __name__ == "__main__":
    main()
