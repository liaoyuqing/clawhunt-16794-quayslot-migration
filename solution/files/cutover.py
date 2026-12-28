"""Cutover service: outbox relay, shadow comparison, compensation and phase control."""
import hashlib

import httpx
from fastapi import Body, Header
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .common import (ApiError, auth_tenant, create_app, emit_outbox, fingerprint, get_phase,
                     idem_lookup, idem_store, iso, require_fields)
from .config import legacy_url, now_utc
from .db import get_engine

app = create_app("cutover")

COMPARE_FIELDS = ("container_no", "cargo_class", "window_id", "service_date", "status")
ALLOWED_TRANSITIONS = {
    "dual": {"cutover", "rollback"},
    "cutover": {"rollback", "dual"},
    "rollback": {"dual", "cutover"},
}


def _pending_count(conn):
    return int(conn.execute(text("SELECT count(*) FROM outbox WHERE status = 'pending'")).scalar() or 0)


def _relay(limit=200):
    engine = get_engine()
    processed = 0
    sent = 0
    failed = 0
    for _ in range(int(limit)):
        with engine.connect() as conn:
            ev = conn.execute(
                text("SELECT id, event_id, tenant_id, op, payload, request_id FROM outbox WHERE status = 'pending' ORDER BY id LIMIT 1")
            ).mappings().first()
        if ev is None:
            break
        processed += 1
        ok = False
        err = None
        try:
            resp = httpx.post(
                legacy_url() + "/legacy/events",
                json={"event_id": ev["event_id"], "request_id": ev["request_id"], "op": ev["op"], "payload": ev["payload"]},
                timeout=8.0,
            )
            ok = resp.status_code in (200, 201)
            if not ok:
                err = "legacy_status_" + str(resp.status_code)
        except Exception as exc:
            err = type(exc).__name__
        with engine.begin() as conn:
            if ok:
                conn.execute(
                    text("UPDATE outbox SET status = 'sent', attempts = attempts + 1, sent_at = :now, last_error = NULL WHERE id = :id AND status = 'pending'"),
                    {"now": now_utc(), "id": ev["id"]},
                )
                sent += 1
            else:
                conn.execute(
                    text("UPDATE outbox SET attempts = attempts + 1, last_error = :err WHERE id = :id AND status = 'pending'"),
                    {"err": err, "id": ev["id"]},
                )
                failed += 1
                break
    with engine.connect() as conn:
        pending = _pending_count(conn)
    return {"processed": processed, "sent": sent, "failed": failed, "pending": pending}


@app.post("/outbox/relay")
def outbox_relay(payload: dict = Body(default={}), x_tenant_id: str | None = Header(default=None),
                 x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        auth_tenant(conn, x_tenant_id, x_tenant_token)
    limit = 200
    if isinstance(payload, dict) and payload.get("limit") is not None:
        try:
            limit = max(1, min(int(payload["limit"]), 1000))
        except (TypeError, ValueError):
            raise ApiError(400, "INVALID_LIMIT", "limit must be an integer")
    return _relay(limit)


@app.get("/cutover/state")
def cutover_state(x_tenant_id: str | None = Header(default=None), x_tenant_token: str | None = Header(default=None)):
    engine = get_engine()
    with engine.connect() as conn:
        auth_tenant(conn, x_tenant_id, x_tenant_token)
        phase = get_phase(conn)
        pending = _pending_count(conn)
        row = conn.execute(text("SELECT changed_at, changed_by FROM cutover_state WHERE id = 1")).mappings().first()
        return {"phase": phase, "pending_outbox": pending,
                "changed_at": iso(row["changed_at"]) if row else None, "changed_by": row["changed_by"] if row else None}


@app.post("/cutover/phase")
def set_phase(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
              x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id", "phase"])
    request_id = str(payload["request_id"])
    phase = str(payload["phase"])
    if phase not in ("dual", "cutover", "rollback"):
        raise ApiError(400, "INVALID_PHASE", "phase must be dual, cutover or rollback")
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        prev = conn.execute(
            text("SELECT phase FROM cutover_transitions WHERE request_id = :r"), {"r": request_id}
        ).mappings().first()
        if prev is not None:
            if prev["phase"] != phase:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "request_id was already used for another phase")
            row = conn.execute(text("SELECT result_json FROM cutover_transitions WHERE request_id = :r"), {"r": request_id}).first()
            stored = row[0]
            if stored is not None:
                return dict(stored, replayed=True)
        state = conn.execute(text("SELECT phase FROM cutover_state WHERE id = 1 FOR UPDATE")).first()
        current = state[0]
        if phase == current:
            raise ApiError(409, "SAME_PHASE", "cutover state is already in this phase")
        if phase not in ALLOWED_TRANSITIONS[current]:
            raise ApiError(409, "INVALID_TRANSITION", f"cannot move from {current} to {phase}")
        pending_before = _pending_count(conn)
        if phase == "rollback" and pending_before > 0:
            raise ApiError(409, "OUTBOX_PENDING", "outbox must be drained before entering rollback")
        now = now_utc()
        conn.execute(
            text("UPDATE cutover_state SET phase = :p, changed_at = :now, changed_by = :by WHERE id = 1"),
            {"p": phase, "now": now, "by": request_id},
        )
        emit_outbox(conn, tenant_id, "phase_set", {"phase": phase}, request_id,
                    event_id=f"phase:{request_id}:{phase}", now=now)
        conn.execute(
            text("INSERT INTO cutover_transitions(request_id, phase, previous_phase, result_json, created_at) "
                 "VALUES (:r, :p, :prev, NULL, :now)"),
            {"r": request_id, "p": phase, "prev": current, "now": now},
        )
    relay = _relay(50)
    body = {"request_id": request_id, "phase": phase, "previous_phase": current,
            "relayed": relay["sent"] > 0, "pending_outbox": relay["pending"]}
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE cutover_transitions SET result_json = CAST(:j AS jsonb) WHERE request_id = :r"),
            {"j": __import__("json").dumps(body), "r": request_id},
        )
    return body


def _target_rows(conn, tenant_id):
    rows = conn.execute(
        text("SELECT reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status "
             "FROM reservations WHERE tenant_id = :t ORDER BY reservation_id"),
        {"t": tenant_id},
    ).mappings().all()
    return [{
        "reservation_id": r["reservation_id"], "tenant_id": r["tenant_id"], "container_no": r["container_no"],
        "cargo_class": r["cargo_class"], "window_id": r["window_id"], "service_date": str(r["service_date"]),
        "status": r["status"],
    } for r in rows]


def _legacy_rows(tenant_id):
    try:
        resp = httpx.get(legacy_url() + "/legacy/reservations", params={"tenant_id": tenant_id}, timeout=4.0)
    except Exception as exc:
        raise ApiError(502, "LEGACY_UNAVAILABLE", type(exc).__name__)
    if resp.status_code != 200:
        raise ApiError(502, "LEGACY_UNAVAILABLE", "legacy returned " + str(resp.status_code))
    data = resp.json()
    rows = data.get("reservations", [])
    return sorted(rows, key=lambda r: r["reservation_id"])


def _compare(target_rows, legacy_rows):
    target = {r["reservation_id"]: r for r in target_rows}
    legacy = {r["reservation_id"]: r for r in legacy_rows}
    mismatches = []
    for rid in sorted(set(target) | set(legacy)):
        t = target.get(rid)
        l = legacy.get(rid)
        if t is not None and l is None:
            mismatches.append({"reservation_id": rid, "kind": "missing_in_legacy"})
            continue
        if l is not None and t is None:
            mismatches.append({"reservation_id": rid, "kind": "missing_in_target"})
            continue
        for field in COMPARE_FIELDS:
            if str(t[field]) != str(l[field]):
                mismatches.append({"reservation_id": rid, "kind": "field_mismatch", "field": field,
                                   "target": str(t[field]), "legacy": str(l[field])})
    return mismatches


def _run_id(mode, request_id, tenant_id):
    raw = f"{mode}|{tenant_id}|{request_id}".encode("utf-8")
    return "run-" + hashlib.sha256(raw).hexdigest()[:12]


@app.post("/reconcile/shadow")
def shadow_compare(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
                   x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id"])
    request_id = str(payload["request_id"])
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("shadow", tenant_id, request_id)
        hit = idem_lookup(conn, request_id, "shadow", fp)
        if hit is not None:
            return JSONResponse(status_code=hit["status_code"], content=dict(hit["body"], replayed=True))
        target_rows = _target_rows(conn, tenant_id)
        legacy_rows = _legacy_rows(tenant_id)
        mismatches = _compare(target_rows, legacy_rows)
        run_id = _run_id("shadow", request_id, tenant_id)
        now = now_utc()
        conn.execute(
            text("INSERT INTO reconcile_runs(run_id, tenant_id, mode, request_id, mismatches, compensated, created_at) "
                 "VALUES (:id, :t, 'shadow', :req, CAST(:mm AS jsonb), 0, :now)"),
            {"id": run_id, "t": tenant_id, "req": request_id, "mm": __import__("json").dumps(mismatches), "now": now},
        )
        body = {"run_id": run_id, "mode": "shadow", "request_id": request_id, "tenant_id": tenant_id,
                "checked": len(target_rows), "mismatch_count": len(mismatches), "mismatches": mismatches}
        idem_store(conn, request_id, tenant_id, "shadow", fp, 200, body, now)
        return body


@app.post("/reconcile/compensate")
def compensate(payload: dict = Body(...), x_tenant_id: str | None = Header(default=None),
               x_tenant_token: str | None = Header(default=None)):
    require_fields(payload, ["request_id"])
    request_id = str(payload["request_id"])
    engine = get_engine()
    with engine.begin() as conn:
        tenant_id = auth_tenant(conn, x_tenant_id, x_tenant_token)
        fp = fingerprint("compensate", tenant_id, request_id)
        hit = idem_lookup(conn, request_id, "compensate", fp)
        if hit is not None:
            return JSONResponse(status_code=hit["status_code"], content=dict(hit["body"], replayed=True))
        target_rows = _target_rows(conn, tenant_id)
        legacy_rows = _legacy_rows(tenant_id)
        mismatches = _compare(target_rows, legacy_rows)
        target = {r["reservation_id"]: r for r in target_rows}
        legacy = {r["reservation_id"]: r for r in legacy_rows}
        now = now_utc()
        events = 0
        for rid in sorted(set(target) | set(legacy)):
            t = target.get(rid)
            l = legacy.get(rid)
            if t is not None:
                if l is not None and all(str(t[f]) == str(l[f]) for f in COMPARE_FIELDS):
                    continue
                event_id = f"comp:{request_id}:{rid}"
                result = conn.execute(
                    text("INSERT INTO outbox(event_id, tenant_id, op, payload, request_id, status, created_at) "
                         "VALUES (:e, :t, 'reservation_upsert', CAST(:p AS jsonb), :req, 'pending', :now) ON CONFLICT (event_id) DO NOTHING"),
                    {"e": event_id, "t": tenant_id, "p": __import__("json").dumps(t), "req": request_id, "now": now},
                )
                events += result.rowcount if result.rowcount and result.rowcount > 0 else 0
            else:
                event_id = f"comp:{request_id}:{rid}:delete"
                payload_row = {"reservation_id": rid, "tenant_id": tenant_id}
                result = conn.execute(
                    text("INSERT INTO outbox(event_id, tenant_id, op, payload, request_id, status, created_at) "
                         "VALUES (:e, :t, 'reservation_delete', CAST(:p AS jsonb), :req, 'pending', :now) ON CONFLICT (event_id) DO NOTHING"),
                    {"e": event_id, "t": tenant_id, "p": __import__("json").dumps(payload_row), "req": request_id, "now": now},
                )
                events += result.rowcount if result.rowcount and result.rowcount > 0 else 0
        run_id = _run_id("compensate", request_id, tenant_id)
        conn.execute(
            text("INSERT INTO reconcile_runs(run_id, tenant_id, mode, request_id, mismatches, compensated, created_at) "
                 "VALUES (:id, :t, 'compensate', :req, CAST(:mm AS jsonb), :c, :now)"),
            {"id": run_id, "t": tenant_id, "req": request_id, "mm": __import__("json").dumps(mismatches),
             "c": events, "now": now},
        )
        body = {"run_id": run_id, "mode": "compensate", "request_id": request_id, "tenant_id": tenant_id,
                "checked": len(target_rows), "mismatch_count": len(mismatches), "mismatches": mismatches,
                "compensated": events}
        idem_store(conn, request_id, tenant_id, "compensate", fp, 200, body, now)
    relay = _relay(500)
    body.update({"relay": relay, "pending_after": relay["pending"]})
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE idempotency SET response_json = CAST(:j AS jsonb) WHERE request_id = :r"),
            {"j": __import__("json").dumps(body), "r": request_id},
        )
    return body


def main():
    import os
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8104")), log_level="warning")


if __name__ == "__main__":
    main()
