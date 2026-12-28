"""Compute a canonical digest of the seeded PostgreSQL + legacy MySQL state."""
import hashlib
import json
import sys
from pathlib import Path

import psycopg
import pymysql

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, pg_env  # noqa: E402


def postgres_snapshot(env):
    dsn = ("postgresql://" + env["PG_USER"] + ":" + env["PG_PASSWORD"] + "@" + env["PG_HOST"] + ":"
           + env["PG_PORT"] + "/" + env["PG_DATABASE"])
    snap = {}
    with psycopg.connect(dsn, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT tenant_id, token, display_name FROM tenants ORDER BY tenant_id")
            snap["tenants"] = [list(r) for r in cur.fetchall()]
            cur.execute("SELECT window_id, tenant_id, service_date::text, window_start, window_end, cutoff_minutes, capacity FROM windows ORDER BY window_id")
            snap["windows"] = [[r[0], r[1], r[2], r[3].isoformat(), r[4].isoformat(), r[5], r[6]] for r in cur.fetchall()]
            cur.execute("SELECT window_id, capacity, remaining FROM quota ORDER BY window_id")
            snap["quota"] = [list(r) for r in cur.fetchall()]
            cur.execute("SELECT crane_id, tenant_id, display_name FROM cranes ORDER BY crane_id")
            snap["cranes"] = [list(r) for r in cur.fetchall()]
            cur.execute("SELECT shift_id, crane_id, service_date::text, shift_code, capacity_moves, used_moves FROM crane_shifts ORDER BY shift_id")
            snap["crane_shifts"] = [list(r) for r in cur.fetchall()]
            cur.execute("SELECT reservation_id, tenant_id, container_no, cargo_class, window_id, service_date::text, status FROM reservations ORDER BY reservation_id")
            snap["reservations"] = [list(r) for r in cur.fetchall()]
            cur.execute("SELECT phase FROM cutover_state WHERE id = 1")
            snap["phase"] = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM outbox")
            snap["outbox_count"] = cur.fetchone()[0]
    return snap


def legacy_snapshot(env):
    conn = pymysql.connect(host=env["MYSQL_HOST"], port=int(env["MYSQL_PORT"]), user=env["MYSQL_USER"],
                           password=env["MYSQL_PASSWORD"], database=env["MYSQL_DATABASE"], connect_timeout=10,
                           cursorclass=pymysql.cursors.Cursor)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT reservation_id, tenant_id, container_no, cargo_class, window_id, DATE_FORMAT(service_date, '%%Y-%%m-%%d'), status FROM legacy_reservations ORDER BY reservation_id")
            reservations = [list(r) for r in cur.fetchall()]
            cur.execute("SELECT phase FROM legacy_state WHERE id = 1")
            phase = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM legacy_events")
            events = cur.fetchone()[0]
    finally:
        conn.close()
    return {"reservations": reservations, "phase": phase, "events": events}


def main():
    env = pg_env()
    seed_file = ROOT / "environment" / "app" / "quayslot" / "seed_data.json"
    data = {
        "postgres": postgres_snapshot(env),
        "legacy": legacy_snapshot(env),
        "seed_file_sha256": hashlib.sha256(seed_file.read_bytes()).hexdigest(),
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    result = {"sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(), "components": data}
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
