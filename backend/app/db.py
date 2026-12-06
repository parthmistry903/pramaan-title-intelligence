"""PostgreSQL engine and sessions, the Redis client, and table creation (ARCHITECTURE §5, §8)."""

from collections.abc import Iterator

import redis
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import DATABASE_URL, REDIS_URL

# pool_pre_ping replaces connections the database closed (e.g. after a db restart) instead of failing a request
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)
redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)


class Base(DeclarativeBase):
    """Parent of every table in models.py."""


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    with SessionLocal() as session:
        yield session


def create_tables() -> None:
    """Enable PostGIS and create every table in models.py. Safe to repeat; there are no migrations yet (§15)."""
    import app.models  # noqa: F401  -- imported here, not at the top, because models.py imports Base from this file

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    Base.metadata.create_all(engine)
