"""Risk over HTTP: a parcel carries its latest score (cached in Redis until a new score lands), analysts queue fresh
scores and poll the job, and everyone can read the model card (FR-6, NFR-1, NFR-2, NFR-6)."""

import time

import pytest
from sqlalchemy import func, select

from app.data.seed import DEMO_PASSWORD
from app.db import SessionLocal, redis_client
from app.models import Parcel, RiskScore
from app.worker import PARCEL_CACHE, celery_app, score_parcels


def sign_in(client, role: str = "analyst"):
    client.post("/api/v1/auth/login", json={"email": f"{role}@pramaan.demo", "password": DEMO_PASSWORD})
    return client


def first_parcel() -> int:
    with SessionLocal() as db:
        return db.scalar(select(Parcel.id).where(Parcel.risk_tier != "UNCLEAR").order_by(Parcel.id).limit(1))


@pytest.fixture
def eager():
    """Run queued tasks at once, inside the test (conftest keeps their results for /jobs)."""
    celery_app.conf.task_always_eager = True
    yield
    celery_app.conf.task_always_eager = False


def test_a_parcel_carries_its_latest_score(client):
    parcel = sign_in(client, "buyer").get(f"/api/v1/parcels/{first_parcel()}").json()
    risk = parcel["risk"]
    assert parcel["risk_tier"] == risk["tier"] != "UNCLEAR"
    assert 0 < risk["probability"] < 1 and 1 <= len(risk["reasons"]) <= 5
    assert risk["model_version"].startswith("v1-") and len(risk["input_hash"]) == 64


def test_the_parcel_is_cached_until_a_new_score_lands(client):
    parcel_id = first_parcel()
    first = sign_in(client).get(f"/api/v1/parcels/{parcel_id}").json()
    assert redis_client.get(PARCEL_CACHE.format(parcel_id))
    assert client.get(f"/api/v1/parcels/{parcel_id}").json() == first  # the cached answer is the same answer
    score_parcels([parcel_id])
    assert redis_client.get(PARCEL_CACHE.format(parcel_id)) is None  # the new score dropped the cached answer
    again = client.get(f"/api/v1/parcels/{parcel_id}").json()
    assert again["risk"]["created_at"] > first["risk"]["created_at"]
    assert again["risk"]["probability"] == first["risk"]["probability"]  # same model, same records, same answer


def test_an_analyst_queues_a_score_and_polls_the_job(client, eager):
    parcel_id = first_parcel()
    with SessionLocal() as db:
        logged = db.scalar(select(func.count()).select_from(RiskScore).where(RiskScore.parcel_id == parcel_id))
    queued = sign_in(client).post(f"/api/v1/parcels/{parcel_id}/score")
    assert queued.status_code == 202
    job = client.get(f"/api/v1/jobs/{queued.json()['job_id']}").json()
    assert job["status"] == "SUCCESS" and job["result"]["tier"] in ("LOW", "MEDIUM", "HIGH")
    with SessionLocal() as db:  # every prediction is logged (NFR-6)
        assert (
            db.scalar(select(func.count()).select_from(RiskScore).where(RiskScore.parcel_id == parcel_id)) == logged + 1
        )


def test_only_analysts_and_admins_queue_scores(client):
    parcel_id = first_parcel()
    for role in ("buyer", "developer"):
        assert sign_in(client, role).post(f"/api/v1/parcels/{parcel_id}/score").status_code == 403
    assert sign_in(client).post("/api/v1/parcels/99999999/score").status_code == 404


def test_an_unknown_job_reads_as_pending(client):
    assert sign_in(client).get("/api/v1/jobs/no-such-job").json() == {
        "job_id": "no-such-job",
        "status": "PENDING",
        "result": None,
        "error": None,
    }


def test_everyone_signed_in_reads_the_model_card(client):
    assert client.get("/api/v1/model/card").status_code == 401
    card = sign_in(client, "buyer").get("/api/v1/model/card").json()
    assert card["model_version"].startswith("v1-") and "xgboost" in card["metrics"] and card["limitations"]


def test_scoring_with_shap_takes_well_under_two_seconds():  # NFR-2
    started = time.perf_counter()
    score_parcels([first_parcel()])
    assert time.perf_counter() - started < 2
