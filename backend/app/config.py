"""Settings read from the environment; .env.example lists each one with a safe default (NFR-8, NFR-9)."""

import os
from datetime import date
from pathlib import Path

DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]
JWT_SECRET = os.environ["JWT_SECRET"]
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"
ADMIN_EMAIL = os.environ["ADMIN_EMAIL"].strip().lower()
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]
SEED = int(os.environ.get("SEED", "42"))  # the same seed always generates the same records and labels
PARCEL_COUNT = int(os.environ.get("PARCEL_COUNT", "10000"))
# The trained model and its card: a Docker volume shared by seed, api and worker (the tests use a temporary folder)
ARTIFACTS_DIR = Path(os.environ.get("ARTIFACTS_DIR", "/artifacts"))

# The synthetic records are a snapshot of this day, and every rule that needs "today" uses it. So the stored map
# summary, the model's training features and the flags computed on read always agree, on whatever day the demo runs.
AS_OF = date(2026, 12, 1)

# HS256 wants a key at least as long as its 32-byte hash; refuse to start with a guessable one.
if len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET must be at least 32 characters (see .env.example)")
