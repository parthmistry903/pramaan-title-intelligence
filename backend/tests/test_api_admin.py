"""The admin console's API: counts, latency samples from every request but /health, queue depth, dead letters, score
drift against the training scores, retraining on the worker and the user list (NFR-12, NFR-6, FR-12). Roles are in
test_api_roles.py."""

import json

import numpy as np
import pytest
from sqlalchemy import func, select

from app.db import SessionLocal, redis_client
from app.models import Parcel, User
from app.routes import admin
from app.worker import DEAD_LETTER_KEY, ping


def stats(client, bearer) -> dict:
    response = client.get("/api/v1/admin/stats", headers=bearer("admin"))
    assert response.status_code == 200, response.text
    return response.json()


def test_stats_count_what_is_stored(client, bearer):
    result = stats(client, bearer)
    with SessionLocal() as db:
        parcels = db.scalar(select(func.count()).select_from(Parcel))
        scored = db.scalar(select(func.count()).select_from(Parcel).where(Parcel.risk_tier.is_not(None)))
    assert result["parcels"] == parcels and sum(result["tiers"].values()) == scored
    assert result["predictions"] >= scored and result["users"] >= 5 and result["model_version"].startswith("v1-")


def test_every_request_but_the_healthcheck_leaves_a_latency_sample(client, bearer):
    for _ in range(3):
        client.get("/api/v1/health")
        client.get("/api/v1/model/card", headers=bearer("buyer"))
    latency = stats(client, bearer)["latency"]  # Redis starts empty in every test
    assert latency["samples"] == 3 and 0 < latency["p50_ms"] <= latency["p95_ms"]
    redis_client.ltrim(admin.LATENCY_KEY, 1, 0)  # empty the list
    assert stats(client, bearer)["latency"] == {"samples": 0, "p50_ms": None, "p95_ms": None}


def test_queue_depth_and_dead_letters_are_read_from_redis(client, bearer):
    ping.delay()  # no worker serves the tests' Redis database, so the job waits in the queue
    failure = {"task": "app.worker.score_parcel", "task_id": "t-1", "args": [1], "kwargs": {}, "error": "LookupError()"}
    redis_client.lpush(DEAD_LETTER_KEY, json.dumps(failure | {"failed_at": "2026-12-07T10:00:00+00:00"}))
    result = stats(client, bearer)
    assert result["queue_depth"] == 1 and result["dead_letters"] == 1
    assert result["failures"] == [
        {"task": "app.worker.score_parcel", "error": "LookupError()", "failed_at": "2026-12-07T10:00:00Z"}
    ]


def test_the_scores_the_model_was_trained_on_show_no_drift(client, bearer):
    drift = stats(client, bearer)["drift"]
    assert drift["psi"] < 0.1 and len(drift["bins"]) == 10 and drift["bins"][-1]["upper"] is None
    assert sum(b["expected"] for b in drift["bins"]) == pytest.approx(1, abs=1e-3)
    assert sum(b["actual"] for b in drift["bins"]) == pytest.approx(1, abs=1e-3)


def test_psi_is_zero_for_the_same_scores_and_large_for_shifted_ones():
    training = np.random.default_rng(0).beta(2, 6, 5_000)  # skewed to low risk, like the real scores
    reference = {"edges": list(np.quantile(training, np.linspace(0, 1, 11)[1:-1])), "expected": [0.1] * 10}
    assert admin.drift(reference, list(training)).psi == pytest.approx(0, abs=1e-3)
    assert admin.drift(reference, list(np.minimum(training * 2, 0.999))).psi > 0.25
    assert admin.drift(None, list(training)) is None  # a model trained before P6 stored no reference


@pytest.mark.usefixtures("eager")
def test_retrain_trains_a_model_and_scores_every_parcel_on_the_worker(client, bearer):
    queued = client.post("/api/v1/admin/retrain", headers=bearer("admin"))
    assert queued.status_code == 202
    job = client.get(f"/api/v1/jobs/{queued.json()['job_id']}", headers=bearer("admin")).json()
    with SessionLocal() as db:
        parcels = db.scalar(select(func.count()).select_from(Parcel))
    assert job["status"] == "SUCCESS" and job["result"]["scored"] == parcels
    assert job["result"]["model_version"] == stats(client, bearer)["model_version"]  # same records: same version
    again = client.post("/api/v1/admin/retrain", headers=bearer("admin"))  # the public admin cannot keep it busy
    assert again.status_code == 429 and 0 < int(again.headers["retry-after"]) <= admin.RETRAIN_EVERY


def test_users_lists_everyone_with_their_role(client, bearer):
    users = client.get("/api/v1/admin/users", headers=bearer("admin")).json()
    with SessionLocal() as db:
        assert [user["email"] for user in users] == list(db.scalars(select(User.email).order_by(User.id)))
    assert {"email": "buyer@pramaan.demo", "role": "BUYER"}.items() <= next(
        u for u in users if u["role"] == "BUYER"
    ).items()
    assert all("password_hash" not in user for user in users)
