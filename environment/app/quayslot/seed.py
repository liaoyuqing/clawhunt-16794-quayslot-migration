"""Deterministic fixture loader for the target PostgreSQL schema."""
import argparse
import json
import sys
from datetime import datetime, timezone

from sqlalchemy import text

from .config import now_utc, seed_path
from .db import get_engine, reset_engine
from .models import DROP_STATEMENTS, SCHEMA_STATEMENTS


def load_seed():
    with open(seed_path(), "r", encoding="utf-8") as fh:
        return json.load(fh)


def reset_database():
    data = load_seed()
    engine = get_engine()
    seeded_at = datetime.fromisoformat(data["seed_time"].replace("Z", "+00:00"))
    with engine.begin() as conn:
        for stmt in DROP_STATEMENTS:
            conn.execute(text(stmt))
        for stmt in SCHEMA_STATEMENTS:
            conn.execute(text(stmt))
        for t in data["tenants"]:
            conn.execute(
                text("INSERT INTO tenants(tenant_id, token, display_name) VALUES (:a, :b, :c)"),
                {"a": t["tenant_id"], "b": t["token"], "c": t["display_name"]},
            )
        active_by_window = {}
        for r in data["initial_reservations"]:
            if r["status"] == "active":
                active_by_window[r["window_id"]] = active_by_window.get(r["window_id"], 0) + 1
        for w in data["windows"]:
            conn.execute(
                text("INSERT INTO windows(window_id, tenant_id, service_date, window_start, window_end, cutoff_minutes, capacity) "
                     "VALUES (:id, :t, CAST(:sd AS date), CAST(:ws AS timestamptz), CAST(:we AS timestamptz), :cut, :cap)"),
                {"id": w["window_id"], "t": w["tenant_id"], "sd": w["service_date"], "ws": w["window_start"],
                 "we": w["window_end"], "cut": w["cutoff_minutes"], "cap": w["capacity"]},
            )
            remaining = w["capacity"] - active_by_window.get(w["window_id"], 0)
            if remaining < 0:
                raise ValueError("seed drift: more active reservations than capacity in " + w["window_id"])
            conn.execute(
                text("INSERT INTO quota(window_id, tenant_id, capacity, remaining) VALUES (:id, :t, :cap, :rem)"),
                {"id": w["window_id"], "t": w["tenant_id"], "cap": w["capacity"], "rem": remaining},
            )
        for c in data["cranes"]:
            conn.execute(
                text("INSERT INTO cranes(crane_id, tenant_id, display_name) VALUES (:a, :b, :c)"),
                {"a": c["crane_id"], "b": c["tenant_id"], "c": c["display_name"]},
            )
        for s in data["crane_shifts"]:
            conn.execute(
                text("INSERT INTO crane_shifts(shift_id, tenant_id, crane_id, service_date, shift_code, capacity_moves, used_moves) "
                     "VALUES (:id, :t, :c, CAST(:sd AS date), :code, :cap, 0)"),
                {"id": s["shift_id"], "t": s["tenant_id"], "c": s["crane_id"], "sd": s["service_date"],
                 "code": s["shift_code"], "cap": s["capacity_moves"]},
            )
        for r in data["initial_reservations"]:
            conn.execute(
                text("INSERT INTO reservations(reservation_id, tenant_id, container_no, cargo_class, window_id, service_date, status, request_id, created_at, updated_at) "
                     "VALUES (:rid, :t, :c, :cc, :w, CAST(:sd AS date), :st, :req, :now, :now)"),
                {"rid": r["reservation_id"], "t": r["tenant_id"], "c": r["container_no"], "cc": r["cargo_class"],
                 "w": r["window_id"], "sd": r["service_date"], "st": r["status"], "req": r["request_id"], "now": seeded_at},
            )
        conn.execute(
            text("INSERT INTO cutover_state(id, phase, changed_at, changed_by) VALUES (1, 'dual', :now, 'seed')"),
            {"now": seeded_at},
        )
    return {
        "seeded": True,
        "tenants": len(data["tenants"]),
        "windows": len(data["windows"]),
        "cranes": len(data["cranes"]),
        "crane_shifts": len(data["crane_shifts"]),
        "reservations": len(data["initial_reservations"]),
        "epoch": data["epoch"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="QuaySlot seed loader")
    parser.add_argument("--reset", action="store_true", help="drop and recreate the target schema, then reseed")
    args = parser.parse_args(argv)
    if not args.reset:
        parser.error("--reset is required")
    reset_engine()
    summary = reset_database()
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
