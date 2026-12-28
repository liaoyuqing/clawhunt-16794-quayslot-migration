"""PostgreSQL schema for the target system. Applied by quayslot.seed --reset."""

ALL_TABLES = [
    "reconcile_runs",
    "cutover_transitions",
    "cutover_state",
    "outbox",
    "crane_orders",
    "crane_shifts",
    "idempotency",
    "reservations",
    "quota",
    "windows",
    "cranes",
    "tenants",
]

DROP_STATEMENTS = ["DROP TABLE IF EXISTS " + name + " CASCADE" for name in ALL_TABLES]

SCHEMA_STATEMENTS = [
    "CREATE EXTENSION IF NOT EXISTS btree_gist",
    """CREATE TABLE tenants (
        tenant_id text PRIMARY KEY,
        token text NOT NULL UNIQUE,
        display_name text NOT NULL
    )""",
    """CREATE TABLE windows (
        window_id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants(tenant_id),
        service_date date NOT NULL,
        window_start timestamptz NOT NULL,
        window_end timestamptz NOT NULL,
        cutoff_minutes integer NOT NULL CHECK (cutoff_minutes >= 0),
        capacity integer NOT NULL CHECK (capacity >= 0)
    )""",
    """CREATE TABLE quota (
        window_id text PRIMARY KEY REFERENCES windows(window_id),
        tenant_id text NOT NULL REFERENCES tenants(tenant_id),
        capacity integer NOT NULL CHECK (capacity >= 0),
        remaining integer NOT NULL CHECK (remaining >= 0)
    )""",
    """CREATE TABLE reservations (
        reservation_id text PRIMARY KEY,
        seq bigserial NOT NULL,
        tenant_id text NOT NULL REFERENCES tenants(tenant_id),
        container_no text NOT NULL,
        cargo_class text NOT NULL CHECK (cargo_class IN ('dry','dangerous','reefer')),
        window_id text NOT NULL REFERENCES windows(window_id),
        service_date date NOT NULL,
        status text NOT NULL CHECK (status IN ('active','cancelled','bumped')),
        request_id text NOT NULL,
        created_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL
    )""",
    "CREATE UNIQUE INDEX uq_res_active_container ON reservations(tenant_id, container_no) WHERE status = 'active'",
    """CREATE TABLE idempotency (
        request_id text PRIMARY KEY,
        tenant_id text NOT NULL,
        op text NOT NULL,
        fingerprint text NOT NULL,
        status_code integer NOT NULL,
        response_json jsonb NOT NULL,
        created_at timestamptz NOT NULL
    )""",
    """CREATE TABLE cranes (
        crane_id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants(tenant_id),
        display_name text NOT NULL
    )""",
    """CREATE TABLE crane_shifts (
        shift_id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants(tenant_id),
        crane_id text NOT NULL REFERENCES cranes(crane_id),
        service_date date NOT NULL,
        shift_code text NOT NULL CHECK (shift_code IN ('day','night')),
        capacity_moves integer NOT NULL CHECK (capacity_moves >= 0),
        used_moves integer NOT NULL DEFAULT 0 CHECK (used_moves >= 0)
    )""",
    """CREATE TABLE crane_orders (
        order_id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants(tenant_id),
        crane_id text NOT NULL REFERENCES cranes(crane_id),
        shift_id text NOT NULL REFERENCES crane_shifts(shift_id),
        reservation_id text NOT NULL REFERENCES reservations(reservation_id),
        starts_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL,
        moves integer NOT NULL CHECK (moves > 0),
        status text NOT NULL CHECK (status IN ('active','cancelled')),
        request_id text NOT NULL,
        created_at timestamptz NOT NULL,
        updated_at timestamptz NOT NULL,
        CHECK (starts_at < ends_at)
    )""",
    """ALTER TABLE crane_orders ADD CONSTRAINT ex_crane_overlap EXCLUDE USING gist (
        tenant_id WITH =, crane_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&
    ) WHERE (status = 'active')""",
    "CREATE UNIQUE INDEX uq_crane_order_request ON crane_orders(request_id)",
    """CREATE TABLE outbox (
        id bigserial PRIMARY KEY,
        event_id text NOT NULL UNIQUE,
        tenant_id text NOT NULL,
        op text NOT NULL,
        payload jsonb NOT NULL,
        request_id text NOT NULL,
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent')),
        attempts integer NOT NULL DEFAULT 0,
        last_error text,
        created_at timestamptz NOT NULL DEFAULT now(),
        sent_at timestamptz
    )""",
    "CREATE INDEX ix_outbox_pending ON outbox(status, id)",
    """CREATE TABLE cutover_state (
        id integer PRIMARY KEY CHECK (id = 1),
        phase text NOT NULL CHECK (phase IN ('dual','cutover','rollback')),
        changed_at timestamptz NOT NULL,
        changed_by text NOT NULL
    )""",
    """CREATE TABLE cutover_transitions (
        request_id text PRIMARY KEY,
        phase text NOT NULL,
        previous_phase text NOT NULL,
        result_json jsonb,
        created_at timestamptz NOT NULL
    )""",
    """CREATE TABLE reconcile_runs (
        run_id text PRIMARY KEY,
        tenant_id text NOT NULL,
        mode text NOT NULL CHECK (mode IN ('shadow','compensate')),
        request_id text NOT NULL,
        mismatches jsonb NOT NULL,
        compensated integer NOT NULL DEFAULT 0,
        created_at timestamptz NOT NULL
    )""",
]
