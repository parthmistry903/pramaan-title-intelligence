"""Test fixtures: a separate test database, Redis db and model folder with the demo users and their wallets, a small
synthetic world and a model trained on it; an API client; Celery run in-process; and a clean bundle for the engine tests
(ARCHITECTURE §14)."""

import copy
import os
import tempfile

from sqlalchemy.engine import make_url

# Point the app at a throwaway database and Redis db *before* any app module reads the settings,
# so running the tests never touches the demo data.
TEST_DB = make_url(os.environ["DATABASE_URL"]).set(database="pramaan_test")
os.environ["DATABASE_URL"] = TEST_DB.render_as_string(hide_password=False)
os.environ["REDIS_URL"] = os.environ["REDIS_URL"].rsplit("/", 1)[0] + "/15"
os.environ["ARTIFACTS_DIR"] = tempfile.mkdtemp(prefix="pramaan-model-")

import pytest
import xgboost as xgb
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text

from app.data.seed import seed_model, seed_parcels, seed_users, seed_wallets
from app.db import Base, SessionLocal, create_tables, engine, redis_client
from app.engines import features, risk
from app.main import app
from app.models import User
from app.schemas import Bundle
from app.security import create_token
from app.worker import celery_app

# Tests that run tasks eagerly keep their results in Redis, so /jobs can read them. Set before any task is first used:
# Celery copies this setting onto each task then.
celery_app.conf.task_store_eager_result = True

TEST_SEED, TEST_PARCELS = 7, 600  # small enough to load in about a second, big enough to inject every defect


@pytest.fixture(scope="session", autouse=True)
def world():
    """Fresh tables, the demo users and their wallets, a small synthetic world and a model trained on it, once per run."""
    server = create_engine(TEST_DB.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = 'pramaan_test'")):
            conn.execute(text("CREATE DATABASE pramaan_test"))
    server.dispose()
    Base.metadata.drop_all(engine)
    create_tables()
    seed_users()
    seed_wallets()
    world = seed_parcels(TEST_SEED, TEST_PARCELS)
    seed_model()
    return world


@pytest.fixture(autouse=True)
def empty_redis():
    """Every test starts with no rate-limit counters and an empty dead-letter list."""
    redis_client.flushdb()


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def flag_model() -> risk.Model:
    """A model that has learned one thing: late mutations and loans missing from the EC raise the risk. The test world's
    own model learns no flag at all (its 400 gold parcels leave about 150 to train on), so what-if tests use this one."""
    rows, labels = [], []
    for (lag, lien), disputed in {(0, 0): 5, (1, 0): 20, (0, 1): 20, (1, 1): 40}.items():  # of every 50 parcels
        row = dict.fromkeys(features.CODES, 0) | {"MUTATION_LAG": lag, "LIEN_MISMATCH": lien}
        rows += [row | {"ror_holders": 1, "value_inr": 9e6, "district": "Pune"}] * 50
        labels += [1] * disputed + [0] * (50 - disputed)
    booster = xgb.XGBClassifier(n_estimators=20, max_depth=2, random_state=0).fit(risk.frame(rows), labels)
    booster = booster.get_booster()
    booster.set_attr(model_version="v1-flags", platt_a="1", platt_b="0", label_noise="0")  # no calibration to undo
    return risk.Model(booster, "v1-flags", (1.0, 0.0), 0.0)


@pytest.fixture
def bearer():
    """Headers that act as a demo user, by role ("analyst", "developer", …): a Bearer token, so no login and no rate
    limit."""

    def headers(role: str) -> dict:
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.email == f"{role}@pramaan.demo"))
        return {"Authorization": f"Bearer {create_token(user)}"}

    return headers


@pytest.fixture
def eager():
    """Run queued tasks at once, inside the test (their results stay in Redis for /jobs and POST /options)."""
    celery_app.conf.task_always_eager = True
    yield
    celery_app.conf.task_always_eager = False


# A clean 35-year chain: Ramesh sells to Sunil (1991); Sunil dies and Asha, Vijay and Kavita inherit (2006); they
# sell to Meera (2015), who repays a bank loan between 2016 and 2019. Every rule passes on it.
CLEAN_BUNDLE = {
    "parcel": {
        "ulpin": "27002000012345",
        "district": "Pune",
        "taluka": "Haveli",
        "village": "Wagholi",
        "survey_no": "12/1",
        "geometry": {"type": "Polygon", "coordinates": [[[73.99, 18.59], [73.991, 18.59], [73.991, 18.591], [73.99, 18.59]]]},
        "recorded_area_sqm": 10_000,
        "value_inr": 9_000_000,
        "ror_holder_ids": [6],
        "cersai_checked": True,
    },
    "transfers": [
        {"registration_no": "HVL-1991-00001", "kind": "SALE", "deed_date": "1991-03-10", "executant_ids": [1],
         "claimant_ids": [2], "consideration_inr": 150_000},
        {"registration_no": "HVL-2006-00002", "kind": "INHERITANCE", "deed_date": "2006-07-01", "executant_ids": [2],
         "claimant_ids": [3, 4, 5], "heir_ids": [3, 4, 5]},
        {"registration_no": "HVL-2015-00003", "kind": "SALE", "deed_date": "2015-05-20", "executant_ids": [3, 4, 5],
         "claimant_ids": [6], "consideration_inr": 4_500_000},
    ],
    "mutations": [
        {"registration_no": "HVL-1991-00001", "status": "CERTIFIED", "entry_date": "1991-05-10"},
        {"registration_no": "HVL-2006-00002", "status": "CERTIFIED", "entry_date": "2006-09-01"},
        {"registration_no": "HVL-2015-00003", "status": "CERTIFIED", "entry_date": "2015-07-20"},
    ],
    "charges": [
        {"reference_no": "HVL-M-2016-00004", "lender_id": 9, "source": "EC", "amount_inr": 2_000_000,
         "created_on": "2016-01-10", "released_on": "2019-01-10"},
        {"reference_no": "CERSAI-400000000005", "lender_id": 9, "source": "CERSAI", "amount_inr": 2_000_000,
         "created_on": "2016-01-20", "released_on": "2019-01-10"},
    ],
    "parties": {
        1: {"id": 1, "name": "Ramesh Patil", "kind": "INDIVIDUAL", "gender": "M"},
        2: {"id": 2, "name": "Sunil Jadhav", "kind": "INDIVIDUAL", "gender": "M"},
        3: {"id": 3, "name": "Asha Jadhav", "kind": "INDIVIDUAL", "gender": "F"},
        4: {"id": 4, "name": "Vijay Jadhav", "kind": "INDIVIDUAL", "gender": "M"},
        5: {"id": 5, "name": "Kavita Jadhav", "kind": "INDIVIDUAL", "gender": "F"},
        6: {"id": 6, "name": "Meera Kale", "kind": "INDIVIDUAL", "gender": "F"},
        7: {"id": 7, "name": "Anil Jadhav", "kind": "INDIVIDUAL", "gender": "M"},
        8: {"id": 8, "name": "Deepak More", "kind": "INDIVIDUAL", "gender": "M"},
        9: {"id": 9, "name": "Sahyadri Sahakari Bank", "kind": "BANK", "gender": None},
    },
    "polygon_area_sqm": 10_000,
    "zone_overlaps": [],
}  # fmt: skip


@pytest.fixture
def make_bundle():
    """Builds CLEAN_BUNDLE after `edit` has changed a copy of it, for the engine tests."""

    def make(edit=None) -> Bundle:
        data = copy.deepcopy(CLEAN_BUNDLE)
        if edit:
            edit(data)
        return Bundle.model_validate(data)

    return make
