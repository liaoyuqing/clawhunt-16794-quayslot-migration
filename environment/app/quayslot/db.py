"""SQLAlchemy engine helpers (synchronous, psycopg 3)."""
from sqlalchemy import create_engine
from .config import pg_dsn

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(pg_dsn(), pool_pre_ping=True, pool_size=10, max_overflow=20, future=True)
    return _engine


def reset_engine():
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None
