"""Runtime settings. Values come from environment variables only."""
import os
from datetime import datetime, timezone

DEFAULT_EPOCH = "2026-01-04T12:00:00+00:00"
CLASS_PRIORITY = {"dry": 1, "dangerous": 2, "reefer": 3}


def pg_dsn():
    if os.environ.get("PG_DSN"):
        return os.environ["PG_DSN"]
    user = os.environ.get("PG_USER", "quayslot")
    password = os.environ.get("PG_PASSWORD", "quayslot")
    host = os.environ.get("PG_HOST", "localhost")
    port = os.environ.get("PG_PORT", "5432")
    database = os.environ.get("PG_DATABASE", "quayslot")
    scheme = "postgresql+psycopg"
    return f"{scheme}://{user}:{password}@{host}:{port}/{database}"


def legacy_url():
    return os.environ.get("LEGACY_URL", "http://localhost:18080").rstrip("/")


def now_utc():
    raw = os.environ.get("QUAYSLOT_EPOCH", DEFAULT_EPOCH)
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def seed_path():
    if os.environ.get("QUAYSLOT_SEED"):
        return os.environ["QUAYSLOT_SEED"]
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "seed_data.json")
