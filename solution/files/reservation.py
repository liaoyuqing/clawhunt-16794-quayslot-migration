"""Reservation service: booking, reschedule, cancel and quota accounting."""
import hashlib
from datetime import timedelta

from fastapi import Body, Header
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .common import (ApiError, auth_tenant, create_app, emit_outbox, fingerprint, get_phase,
                     idem_lookup, idem_store, require_fields)
from .config import CLASS_PRIORITY, now_utc
from .db import get_engine

app = create_app("reservation")


def _reservation_id(tenant_id, container_no, request_id):
    raw = f"{tenant_id}|{container_no}|{request_id}".encode("utf-8")
    return "res-" + hashlib.sha256(raw).hexdigest()[:12]


def _load_window(conn, tenant_id, window_id):
    row = conn.execute(
        text("SELECT window_id, tenant_id, service_date, window_start, window_end, cutoff_minutes, capacity "
             "FROM windows WHERE window_id = :w AND tenant_id = :t"),
        {"w": window_id, "t": tenant_id},
    ).mappings().first()
    if row is None:
        raise ApiError(404, "WINDOW_NOT_FOUND", "window does not exist for this tenant")
    return row


def _check_bookable(win, service_date):
    if str(win["service_date"]) != service_date:
        raise ApiError(409, "SERVICE_DATE_MISMATCH", "service_date does not match the window service date")
    cutoff_at = win["window_start"] - timedelta(minutes=int(win["cutoff_minutes"]))
    if now_utc() >= cutoff_at:
        raise ApiError(409, "CUTOFF_PASSED", "booking cutoff has passed")


def _reservation_payload(conn, reservation_id):
    row = conn.execute(
        text("SELECT reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status "
             "FROM reservations WHERE reservation_id = :r"),
        {"r": reservation_id},
    ).mappings().first()
    return {
        "reservation_id": row["reservation_id"],
        "tenant_id": row["tenant_id"],
        "container_no": row["container_no"],
        "cargo_class": row["cargo_class"],
        "window_id": row["window_id"],
        "service_date": str(row["service_date"]),
        "status": row["status"],
    }


def _replay(hit, extra=None):
    body = dict(hit["body"])
    if extra:
        body.update(extra)
    return JSONResponse(status_code=hit["status_code"], content=body)


@app.post("/reservations")
def create_reservation(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                       x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id", "container_no", "cargo_class", "window_id", "service_date"])
    request_id = str(payload["request_id"])
    container_no = str(payload["container_no"]).strip().upper()
    cargo_class = str(payload["cargo_class"])
    window_id = str(payload["window_id"])
    service_date = str(payload["service_date"])
    if cargo_class not in CLASS_PRIORITY:
        raise ApiError(400, "INVALID_CARGO_CLASS", "cargo_class must be dry, dangerous or reefer")
    if not container_no:
        raise ApiError(400, "INVALID_CONTAINER", "container_no must not be blank")
    engine = get_engine()
    for attempt in range(2):
        try:
            with engine.begin() as conn:
                tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
                fp = fingerprint("create", tenant_id, container_no, cargo_class, window_id, service_date)
                hit = idem_lookup(conn, request_id, "create", fp)
                if hit is not None:
                    return _replay(hit, {"replayed": True})
                if get_phase(conn) == "rollback":
                    raise ApiError(409, "PHASE_ROLLBACK", "target writes are disabled while legacy is primary")
                win = _load_window(conn, tenant_id, window_id)
                _check_bookable(win, service_date)
                active = conn.execute(
                    text("SELECT reservation_id FROM reservations WHERE tenant_id = :t AND container_no = :c AND status = 'active'"),
                    {"t": tenant_id, "c": container_no},
                ).first()
                if active is not None:
                    raise ApiError(409, "ACTIVE_RESERVATION_EXISTS", "container already has an active reservation")
                now = now_utc()
                dec = conn.execute(
                    text("UPDATE quota SET remaining = remaining - 1 WHERE window_id = :w AND tenant_id = :t AND remaining >= 1 RETURNING remaining"),
                    {"w": window_id, "t": tenant_id},
                ).first()
                bumped = []
                if dec is None:
                    low = conn.execute(
                        text("SELECT reservation_id, cargo_class FROM reservations WHERE window_id = :w AND tenant_id = :t AND status = 'active' "
                             "ORDER BY CASE cargo_class WHEN 'dry' THEN 1 WHEN 'dangerous' THEN 2 ELSE 3 END ASC, seq DESC LIMIT 1"),
                        {"w": window_id, "t": tenant_id},
                    ).mappings().first()
                    if low is None or CLASS_PRIORITY[cargo_class] <= CLASS_PRIORITY[low["cargo_class"]]:
                        raise ApiError(409, "QUOTA_EXHAUSTED", "no remaining quota in window")
                    conn.execute(
                        text("UPDATE reservations SET status = 'bumped', updated_at = :now WHERE reservation_id = :r"),
                        {"now": now, "r": low["reservation_id"]},
                    )
                    bumped.append(low["reservation_id"])
                    emit_outbox(conn, tenant_id, "reservation_upsert",
                                _reservation_payload(conn, low["reservation_id"]), request_id, now=now)
                    remaining = 0
                else:
                    remaining = int(dec[0])
                rid = _reservation_id(tenant_id, container_no, request_id)
                conn.execute(
                    text("INSERT INTO reservations(reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status, request_id, created_at, updated_at) "
                         "VALUES (:rid, :t, :c, :cc, :w, CAST(:sd AS date), 'active', :req, :now, :now)"),
                    {"rid": rid, "t": tenant_id, "c": container_no, "cc": cargo_class, "w": window_id,
                     "sd": service_date, "req": request_id, "now": now},
                )
                body = {
                    "reservation_id": rid, "request_id": request_id, "tenant_id": tenant_id,
                    "container_no": container_no, "cargo_class": cargo_class, "window_id": window_id,
                    "service_date": service_date, "status": "active", "remaining": remaining, "bumped": bumped,
                }
                emit_outbox(conn, tenant_id, "reservation_upsert", _reservation_payload(conn, rid), request_id, now=now)
                idem_store(conn, request_id, tenant_id, "create", fp, 201, body, now)
            return JSONResponse(status_code=201, content=body)
        except IntegrityError as exc:
            err = str(getattr(exc, "orig", exc))
            if attempt == 0 and ("idempotency_pkey" in err or "reservations_pkey" in err):
                continue
            if "uq_res_active_container" in err:
                raise ApiError(409, "ACTIVE_RESERVATION_EXISTS", "container already has an active reservation")
            raise
    raise ApiError(409, "CONFLICT_RETRY", "concurrent idempotent write could not be resolved")


@app.post("/reservations/{reservation_id}/reschedule")
def reschedule_reservation(reservation_id: str, payload: dict = Body(...),
                           x_tenant_id: str | None = Header(default=None),
                           x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id", "window_id", "service_date"])
    request_id = str(payload["request_id"])
    new_window_id = str(payload["window_id"])
    new_service_date = str(payload["service_date"])
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("reschedule", tenant_id, reservation_id, new_window_id, new_service_date)
        hit = idem_lookup(conn, request_id, "reschedule", fp)
        if hit is not None:
            return _replay(hit, {"replayed": True})
        if get_phase(conn) == "rollback":
            raise ApiError(409, "PHASE_ROLLBACK", "target writes are disabled while legacy is primary")
        res = conn.execute(
            text("SELECT reservation_id, window_id, service_date, status, cargo_class, container_no FROM reservations "
                 "WHERE reservation_id = :r AND tenant_id = :t FOR UPDATE"),
            {"r": reservation_id, "t": tenant_id},
        ).mappings().first()
        if res is None:
            raise ApiError(404, "RESERVATION_NOT_FOUND", "reservation not found")
        if res["status"] != "active":
            raise ApiError(409, "RESERVATION_NOT_ACTIVE", "only active reservations can be rescheduled")
        win = _load_window(conn, tenant_id, new_window_id)
        _check_bookable(win, new_service_date)
        if new_window_id == res["window_id"]:
            raise ApiError(409, "SAME_WINDOW", "reservation is already in this window")
        take = conn.execute(
            text("UPDATE quota SET remaining = remaining - 1 WHERE window_id = :w AND tenant_id = :t AND remaining >= 1 RETURNING remaining"),
            {"w": new_window_id, "t": tenant_id},
        ).first()
        if take is None:
            raise ApiError(409, "QUOTA_EXHAUSTED", "no remaining quota in target window")
        conn.execute(
            text("UPDATE quota SET remaining = remaining + 1 WHERE window_id = :w AND tenant_id = :t"),
            {"w": res["window_id"], "t": tenant_id},
        )
        now = now_utc()
        conn.execute(
            text("UPDATE reservations SET window_id = :w, service_date = CAST(:sd AS date), updated_at = :now WHERE reservation_id = :r"),
            {"w": new_window_id, "sd": new_service_date, "now": now, "r": reservation_id},
        )
        body = {
            "reservation_id": reservation_id, "request_id": request_id, "tenant_id": tenant_id,
            "status": "active", "window_id": new_window_id, "previous_window_id": res["window_id"],
            "service_date": new_service_date, "remaining": int(take[0]),
        }
        emit_outbox(conn, tenant_id, "reservation_upsert", _reservation_payload(conn, reservation_id), request_id, now=now)
        idem_store(conn, request_id, tenant_id, "reschedule", fp, 200, body, now)
        return body


@app.post("/reservations/{reservation_id}/cancel")
def cancel_reservation(reservation_id: str, payload: dict = Body(...),
                       x_tenant_id: str | None = Header(default=None),
                       x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id"])
    request_id = str(payload["request_id"])
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("cancel", tenant_id, reservation_id)
        hit = idem_lookup(conn, request_id, "cancel", fp)
        if hit is not None:
            return _replay(hit, {"replayed": True})
        if get_phase(conn) == "rollback":
            raise ApiError(409, "PHASE_ROLLBACK", "target writes are disabled while legacy is primary")
        res = conn.execute(
            text("SELECT reservation_id, window_id, status FROM reservations WHERE reservation_id = :r AND tenant_id = :t FOR UPDATE"),
            {"r": reservation_id, "t": tenant_id},
        ).mappings().first()
        if res is None:
            raise ApiError(404, "RESERVATION_NOT_FOUND", "reservation not found")
        now = now_utc()
        released = False
        new_status = res["status"]
        if res["status"] == "active":
            conn.execute(
                text("UPDATE reservations SET status = 'cancelled', updated_at = :now WHERE reservation_id = :r"),
                {"now": now, "r": reservation_id},
            )
            conn.execute(
                text("UPDATE quota SET remaining = remaining + 1 WHERE window_id = :w AND tenant_id = :t"),
                {"w": res["window_id"], "t": tenant_id},
            )
            new_status = "cancelled"
            released = True
            emit_outbox(conn, tenant_id, "reservation_upsert", _reservation_payload(conn, reservation_id), request_id, now=now)
        remaining = conn.execute(
            text("SELECT remaining FROM quota WHERE window_id = :w AND tenant_id = :t"),
            {"w": res["window_id"], "t": tenant_id},
        ).scalar()
        body = {
            "reservation_id": reservation_id, "request_id": request_id, "tenant_id": tenant_id,
            "status": new_status, "released": released, "remaining": int(remaining) if remaining is not None else 0,
        }
        idem_store(conn, request_id, tenant_id, "cancel", fp, 200, body, now)
        return body


@app.get("/reservations/{reservation_id}")
def get_reservation(reservation_id: str, x_tenant_id: str | None = Header(default=None),
                    x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        row = conn.execute(
            text("SELECT reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status, request_id, created_at, updated_at "
                 "FROM reservations WHERE reservation_id = :r AND tenant_id = :t"),
            {"r": reservation_id, "t": tenant_id},
        ).mappings().first()
        if row is None:
            raise ApiError(404, "RESERVATION_NOT_FOUND", "reservation not found")
        return {
            "reservation_id": row["reservation_id"], "tenant_id": row["tenant_id"],
            "container_no": row["container_no"], "cargo_class": row["cargo_class"],
            "window_id": row["window_id"], "service_date": str(row["service_date"]),
            "status": row["status"], "request_id": row["request_id"],
        }


@app.get("/reservations")
def list_reservations(status: str | None = None, window_id: str | None = None,
                      x_tenant_id: str | None = Header(default=None),
                      x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        sql = ("SELECT reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status "
               "FROM reservations WHERE tenant_id = :t")
        params = {"t": tenant_id}
        if status:
            sql += " AND status = :s"
            params["s"] = status
        if window_id:
            sql += " AND window_id = :w"
            params["w"] = window_id
        sql += " ORDER BY created_at, reservation_id"
        rows = conn.execute(text(sql), params).mappings().all()
        return {"reservations": [
            {"reservation_id": r["reservation_id"], "tenant_id": r["tenant_id"], "container_no": r["container_no"],
             "cargo_class": r["cargo_class"], "window_id": r["window_id"], "service_date": str(r["service_date"]),
             "status": r["status"]} for r in rows
        ]}


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8101")), log_level="warning")


if __name__ == "__main__":
    main()
