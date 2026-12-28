"""Crane service: shift capacity and overlap-safe work orders."""
import hashlib
from datetime import datetime, timezone

from fastapi import Body, Header
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .common import ApiError, auth_tenant, create_app, emit_outbox, fingerprint, get_phase, idem_lookup, idem_store, iso, require_fields
from .config import now_utc
from .db import get_engine

app = create_app("crane")


def _parse_dt(value):
    if not isinstance(value, str):
        raise ApiError(400, "INVALID_TIMESTAMP", "timestamps must be ISO-8601 strings")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(400, "INVALID_TIMESTAMP", "timestamps must be ISO-8601 strings")
    if dt.tzinfo is None:
        raise ApiError(400, "INVALID_TIMESTAMP", "timestamps must include a timezone")
    return dt.astimezone(timezone.utc)


def _order_payload(conn, order_id):
    row = conn.execute(
        text("SELECT order_id, tenant_id, crane_id, shift_id, reservation_id, starts_at, ends_at, moves, status FROM crane_orders WHERE order_id = :o"),
        {"o": order_id},
    ).mappings().first()
    return {
        "order_id": row["order_id"], "tenant_id": row["tenant_id"], "crane_id": row["crane_id"],
        "shift_id": row["shift_id"], "reservation_id": row["reservation_id"],
        "starts_at": iso(row["starts_at"]), "ends_at": iso(row["ends_at"]),
        "moves": int(row["moves"]), "status": row["status"],
    }


def _get_shift(conn, tenant_id, shift_id):
    row = conn.execute(
        text("SELECT shift_id, tenant_id, crane_id, service_date, shift_code, capacity_moves, used_moves "
             "FROM crane_shifts WHERE shift_id = :s AND tenant_id = :t"),
        {"s": shift_id, "t": tenant_id},
    ).mappings().first()
    if row is None:
        raise ApiError(404, "SHIFT_NOT_FOUND", "crane shift does not exist for this tenant")
    return row


@app.get("/shifts")
def list_shifts(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        rows = conn.execute(
            text("SELECT shift_id, crane_id, service_date, shift_code, capacity_moves, used_moves FROM crane_shifts WHERE tenant_id = :t ORDER BY shift_id"),
            {"t": tenant_id},
        ).mappings().all()
        return {"shifts": [{"shift_id": r["shift_id"], "crane_id": r["crane_id"], "service_date": str(r["service_date"]),
                            "shift_code": r["shift_code"], "capacity_moves": int(r["capacity_moves"]),
                            "used_moves": int(r["used_moves"])} for r in rows]}


@app.get("/crane-orders")
def list_orders(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        rows = conn.execute(
            text("SELECT order_id, crane_id, shift_id, reservation_id, starts_at, ends_at, moves, status FROM crane_orders WHERE tenant_id = :t ORDER BY created_at, order_id"),
            {"t": tenant_id},
        ).mappings().all()
        return {"orders": [{"order_id": r["order_id"], "crane_id": r["crane_id"], "shift_id": r["shift_id"],
                            "reservation_id": r["reservation_id"], "starts_at": iso(r["starts_at"]), "ends_at": iso(r["ends_at"]),
                            "moves": int(r["moves"]), "status": r["status"]} for r in rows]}


@app.post("/crane-orders")
def create_order(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id", "reservation_id", "crane_id", "shift_id", "starts_at", "ends_at", "moves"])
    request_id = str(payload["request_id"])
    reservation_id = str(payload["reservation_id"])
    crane_id = str(payload["crane_id"])
    shift_id = str(payload["shift_id"])
    starts_at = _parse_dt(payload["starts_at"])
    ends_at = _parse_dt(payload["ends_at"])
    if ends_at <= starts_at:
        raise ApiError(400, "INVALID_INTERVAL", "ends_at must be after starts_at")
    try:
        moves = int(payload["moves"])
    except (TypeError, ValueError):
        raise ApiError(400, "INVALID_MOVES", "moves must be a positive integer")
    if moves < 1:
        raise ApiError(400, "INVALID_MOVES", "moves must be a positive integer")
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("crane_order", tenant_id, reservation_id, crane_id, shift_id, iso(starts_at), iso(ends_at), moves)
        hit = idem_lookup(conn, request_id, "crane_order", fp)
        if hit is not None:
            return JSONResponse(status_code=hit["status_code"], content=dict(hit["body"], replayed=True))
        if get_phase(conn) == "rollback":
            raise ApiError(409, "PHASE_ROLLBACK", "target writes are disabled while legacy is primary")
        res = conn.execute(
            text("SELECT reservation_id, status, service_date FROM reservations WHERE reservation_id = :r AND tenant_id = :t"),
            {"r": reservation_id, "t": tenant_id},
        ).mappings().first()
        if res is None:
            raise ApiError(404, "RESERVATION_NOT_FOUND", "reservation not found for this tenant")
        if res["status"] != "active":
            raise ApiError(409, "RESERVATION_NOT_ACTIVE", "crane orders require an active reservation")
        shift = _get_shift(conn, tenant_id, shift_id)
        if shift["crane_id"] != crane_id:
            raise ApiError(409, "CRANE_SHIFT_MISMATCH", "shift does not belong to the requested crane")
        if str(shift["service_date"]) != str(res["service_date"]):
            raise ApiError(409, "SHIFT_DAY_MISMATCH", "shift service date does not match the reservation service date")
        cap = conn.execute(
            text("UPDATE crane_shifts SET used_moves = used_moves + :m WHERE shift_id = :s AND tenant_id = :t AND used_moves + :m <= capacity_moves RETURNING used_moves"),
            {"m": moves, "s": shift_id, "t": tenant_id},
        ).first()
        if cap is None:
            raise ApiError(409, "SHIFT_CAPACITY", "shift move capacity would be exceeded")
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:c))"), {"c": tenant_id + ":" + crane_id})
        overlap = conn.execute(
            text("SELECT order_id FROM crane_orders WHERE tenant_id = :t AND crane_id = :c AND status = 'active' "
                 "AND starts_at < :end AND ends_at > :start LIMIT 1"),
            {"t": tenant_id, "c": crane_id, "start": starts_at, "end": ends_at},
        ).first()
        if overlap is not None:
            raise ApiError(409, "CRANE_OVERLAP", "order overlaps an active order on this crane")
        order_id = "ord-" + hashlib.sha256(f"{tenant_id}|{request_id}".encode("utf-8")).hexdigest()[:12]
        now = now_utc()
        conn.execute(
            text("INSERT INTO crane_orders(order_id, tenant_id, crane_id, shift_id, reservation_id, starts_at, ends_at, moves, status, request_id, created_at, updated_at) "
                 "VALUES (:o, :t, :c, :s, :res, :start, :end, :m, 'active', :req, :now, :now)"),
            {"o": order_id, "t": tenant_id, "c": crane_id, "s": shift_id, "res": reservation_id,
             "start": starts_at, "end": ends_at, "m": moves, "req": request_id, "now": now},
        )
        body = {"order_id": order_id, "request_id": request_id, "tenant_id": tenant_id, "reservation_id": reservation_id,
                "crane_id": crane_id, "shift_id": shift_id, "starts_at": iso(starts_at), "ends_at": iso(ends_at),
                "moves": moves, "status": "active", "shift_used_moves": int(cap[0])}
        emit_outbox(conn, tenant_id, "crane_order", _order_payload(conn, order_id), request_id, now=now)
        idem_store(conn, request_id, tenant_id, "crane_order", fp, 201, body, now)
        return JSONResponse(status_code=201, content=body)


@app.post("/crane-orders/{order_id}/cancel")
def cancel_order(order_id: str, payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id"])
    request_id = str(payload["request_id"])
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("crane_cancel", tenant_id, order_id)
        hit = idem_lookup(conn, request_id, "crane_cancel", fp)
        if hit is not None:
            return JSONResponse(status_code=hit["status_code"], content=dict(hit["body"], replayed=True))
        if get_phase(conn) == "rollback":
            raise ApiError(409, "PHASE_ROLLBACK", "target writes are disabled while legacy is primary")
        order = conn.execute(
            text("SELECT order_id, shift_id, moves, status FROM crane_orders WHERE order_id = :o AND tenant_id = :t FOR UPDATE"),
            {"o": order_id, "t": tenant_id},
        ).mappings().first()
        if order is None:
            raise ApiError(404, "ORDER_NOT_FOUND", "crane order not found")
        now = now_utc()
        released = False
        new_status = order["status"]
        if order["status"] == "active":
            conn.execute(
                text("UPDATE crane_orders SET status = 'cancelled', updated_at = :now WHERE order_id = :o"),
                {"now": now, "o": order_id},
            )
            conn.execute(
                text("UPDATE crane_shifts SET used_moves = GREATEST(used_moves - :m, 0) WHERE shift_id = :s AND tenant_id = :t"),
                {"m": int(order["moves"]), "s": order["shift_id"], "t": tenant_id},
            )
            new_status = "cancelled"
            released = True
            emit_outbox(conn, tenant_id, "crane_cancel", _order_payload(conn, order_id), request_id, now=now)
        used = conn.execute(
            text("SELECT used_moves FROM crane_shifts WHERE shift_id = :s AND tenant_id = :t"),
            {"s": order["shift_id"], "t": tenant_id},
        ).scalar()
        body = {"order_id": order_id, "request_id": request_id, "tenant_id": tenant_id, "status": new_status,
                "released": released, "shift_used_moves": int(used)}
        idem_store(conn, request_id, tenant_id, "crane_cancel", fp, 200, body, now)
        return body


@app.post("/crane-orders/{order_id}/reassign")
def reassign_order(order_id: str, payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                   x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id", "crane_id", "shift_id", "starts_at", "ends_at"])
    request_id = str(payload["request_id"])
    crane_id = str(payload["crane_id"])
    shift_id = str(payload["shift_id"])
    starts_at = _parse_dt(payload["starts_at"])
    ends_at = _parse_dt(payload["ends_at"])
    if ends_at <= starts_at:
        raise ApiError(400, "INVALID_INTERVAL", "ends_at must be after starts_at")
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("crane_reassign", tenant_id, order_id, crane_id, shift_id, iso(starts_at), iso(ends_at))
        hit = idem_lookup(conn, request_id, "crane_reassign", fp)
        if hit is not None:
            return JSONResponse(status_code=hit["status_code"], content=dict(hit["body"], replayed=True))
        if get_phase(conn) == "rollback":
            raise ApiError(409, "PHASE_ROLLBACK", "target writes are disabled while legacy is primary")
        order = conn.execute(
            text("SELECT order_id, crane_id, shift_id, moves, status FROM crane_orders WHERE order_id = :o AND tenant_id = :t FOR UPDATE"),
            {"o": order_id, "t": tenant_id},
        ).mappings().first()
        if order is None:
            raise ApiError(404, "ORDER_NOT_FOUND", "crane order not found")
        if order["status"] != "active":
            raise ApiError(409, "ORDER_NOT_ACTIVE", "only active orders can be reassigned")
        new_shift = _get_shift(conn, tenant_id, shift_id)
        if new_shift["crane_id"] != crane_id:
            raise ApiError(409, "CRANE_SHIFT_MISMATCH", "shift does not belong to the requested crane")
        old_shift = _get_shift(conn, tenant_id, order["shift_id"])
        if str(new_shift["service_date"]) != str(old_shift["service_date"]):
            raise ApiError(409, "SHIFT_DAY_MISMATCH", "reassign must stay on the same service date")
        moves = int(order["moves"])
        old_moves = moves
        cap = conn.execute(
            text("UPDATE crane_shifts SET used_moves = used_moves + :m - CASE WHEN shift_id = :old THEN :om ELSE 0 END "
                 "WHERE shift_id = :new AND tenant_id = :t "
                 "AND used_moves + :m - CASE WHEN shift_id = :old THEN :om ELSE 0 END <= capacity_moves RETURNING used_moves"),
            {"m": moves, "om": old_moves, "old": order["shift_id"], "new": shift_id, "t": tenant_id},
        ).first()
        if cap is None:
            raise ApiError(409, "SHIFT_CAPACITY", "target shift move capacity would be exceeded")
        if shift_id != order["shift_id"]:
            conn.execute(
                text("UPDATE crane_shifts SET used_moves = GREATEST(used_moves - :m, 0) WHERE shift_id = :s AND tenant_id = :t"),
                {"m": old_moves, "s": order["shift_id"], "t": tenant_id},
            )
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:c))"), {"c": tenant_id + ":" + crane_id})
        overlap = conn.execute(
            text("SELECT order_id FROM crane_orders WHERE tenant_id = :t AND crane_id = :c AND status = 'active' "
                 "AND order_id <> :o AND starts_at < :end AND ends_at > :start LIMIT 1"),
            {"t": tenant_id, "c": crane_id, "o": order_id, "start": starts_at, "end": ends_at},
        ).first()
        if overlap is not None:
            raise ApiError(409, "CRANE_OVERLAP", "order overlaps an active order on the target crane")
        now = now_utc()
        conn.execute(
            text("UPDATE crane_orders SET crane_id = :c, shift_id = :s, starts_at = :start, ends_at = :end, updated_at = :now WHERE order_id = :o"),
            {"c": crane_id, "s": shift_id, "start": starts_at, "end": ends_at, "now": now, "o": order_id},
        )
        body = {"order_id": order_id, "request_id": request_id, "tenant_id": tenant_id, "crane_id": crane_id,
                "shift_id": shift_id, "starts_at": iso(starts_at), "ends_at": iso(ends_at), "moves": moves,
                "status": "active", "shift_used_moves": int(cap[0])}
        emit_outbox(conn, tenant_id, "crane_order", _order_payload(conn, order_id), request_id, now=now)
        idem_store(conn, request_id, tenant_id, "crane_reassign", fp, 200, body, now)
        return body


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8103")), log_level="warning")


if __name__ == "__main__":
    main()
