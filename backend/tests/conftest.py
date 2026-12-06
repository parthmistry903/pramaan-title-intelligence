"""Test fixtures: a separate test database and Redis db, seeded demo users, and an API client (ARCHITECTURE §14)."""

import os

from sqlalchemy.engine import make_url

# Point the app at a throwaway database and Redis db *before* any app module reads the settings,
# so running the tests never touches the demo data.
TEST_DB = make_url(os.environ["DATABASE_URL"]).set(database="pramaan_test")
os.environ["DATABASE_URL"] = TEST_DB.render_as_string(hide_password=False)
os.environ["REDIS_URL"] = os.environ["REDIS_URL"].rsplit("/", 1)[0] + "/15"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.data.seed import seed_users
from app.db import Base, create_tables, engine, redis_client
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def database():
    """Create the test database if needed, then fresh tables and the demo users, once per run."""
    server = create_engine(TEST_DB.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = 'pramaan_test'")):
            conn.execute(text("CREATE DATABASE pramaan_test"))
    server.dispose()
    Base.metadata.drop_all(engine)
    create_tables()
    seed_users()


@pytest.fixture(autouse=True)
def empty_redis():
    """Every test starts with no rate-limit counters and an empty dead-letter list."""
    redis_client.flushdb()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client
