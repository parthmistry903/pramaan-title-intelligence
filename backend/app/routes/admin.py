"""The admin console's data: counts, API latency, the job queue, dead letters and score drift; retraining; and the users
(NFR-12, NFR-6, FR-12, §11). Admins only."""

import json
import logging

import numpy as np
import redis
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from app.config import ARTIFACTS_DIR
from app.db import redis_client
from app.ml import train
from app.models import Option, Parcel, RiskScore, Role, User
from app.schemas import AdminStats, Drift, DriftBin, Failure, JobQueued, Latency, UserOut
from app.security import DB, require_roles
from app.worker import DEAD_LETTER_KEY, retrain

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_roles(Role.ADMIN))])
log = logging.getLogger("pramaan.api")

LATENCY_KEY = "latency_ms"  # a Redis list of the newest API response times, newest first
LATENCY_SAMPLES = 1_000
QUEUE_KEY = "celery"  # Celery's default queue: a Redis list of the jobs no worker has taken yet
FAILURES_SHOWN = 5
EMPTY_BIN = 1e-4  # stands in for a bin with no scores, whose logarithm would be infinite (the usual PSI convention)
# ponytail: one retrain per 10 minutes for everyone. The demo's admin account is public, and a retrain takes the worker
# about half a minute and logs a score for every parcel; skip re-scoring when the version is unchanged if this is not
# enough
RETRAIN_KEY, RETRAIN_EVERY = "ratelimit:retrain", 600


def remember_latency(ms: float) -> None:
    """Keep the newest response times; main.py's middleware calls this for every API request but /health."""
    try:
        redis_client.pipeline().lpush(LATENCY_KEY, ms).ltrim(LATENCY_KEY, 0, LATENCY_SAMPLES - 1).execute()
    except redis.RedisError:  # a lost sample is not worth failing the request it measured
        log.warning("latency sample not stored", exc_info=True)


@router.get("/stats")
def stats(db: DB) -> AdminStats:
    """How the system is doing (NFR-12): counts, p50/p95 latency, queue depth, dead letters and drift."""
    samples = [float(ms) for ms in redis_client.lrange(LATENCY_KEY, 0, -1)]
    p50, p95 = (round(float(ms), 1) for ms in np.percentile(samples, [50, 95])) if samples else (None, None)
    path = ARTIFACTS_DIR / "model_card.json"
    card = json.loads(path.read_text()) if path.exists() else {}
    tiers = select(Parcel.risk_tier, func.count()).where(Parcel.risk_tier.is_not(None)).group_by(Parcel.risk_tier)
    scores = db.scalars(select(Parcel.risk_probability).where(Parcel.risk_probability.is_not(None))).all()
    return AdminStats(
        parcels=db.scalar(select(func.count()).select_from(Parcel)),
        tiers=dict(db.execute(tiers).all()),
        predictions=db.scalar(select(func.count()).select_from(RiskScore)),
        options=db.scalar(select(func.count()).select_from(Option)),
        users=db.scalar(select(func.count()).select_from(User)),
        model_version=card.get("model_version"),
        latency=Latency(samples=len(samples), p50_ms=p50, p95_ms=p95),
        queue_depth=redis_client.llen(QUEUE_KEY),
        dead_letters=redis_client.llen(DEAD_LETTER_KEY),
        failures=[
            Failure.model_validate_json(entry) for entry in redis_client.lrange(DEAD_LETTER_KEY, 0, FAILURES_SHOWN - 1)
        ],
        drift=drift(card.get("drift_reference"), scores),
    )


def drift(reference: dict | None, scores: list[float]) -> Drift | None:
    """Population stability index: Σ (actual − expected) × ln(actual / expected) over the training scores' deciles.
    Below 0.1 the scores are stable, 0.1–0.25 they have moved, above 0.25 the model needs a look. Today's scores are the
    latest score of every parcel, not the newest predictions: the seed scores parcels village by village, so the newest
    1,000 predictions are two villages, which read PSI 0.067 right after training while every parcel reads 0.000."""
    if reference is None or not scores:  # a model trained before P6 stored no reference; retraining adds it
        return None
    expected = np.array(reference["expected"])
    actual = train.shares(np.array(scores), reference["edges"])
    a, e = np.maximum(actual, EMPTY_BIN), np.maximum(expected, EMPTY_BIN)
    uppers = [*reference["edges"], None]
    bins = [DriftBin(upper=u, expected=round(x, 4), actual=round(y, 4)) for u, x, y in zip(uppers, expected, actual)]
    return Drift(psi=round(float(np.sum((a - e) * np.log(a / e))), 4), scores=len(scores), bins=bins)


@router.post("/retrain", status_code=202)
def retrain_model() -> JobQueued:
    """Queue retraining on the worker (NFR-6): a new model from the labelled records, then every parcel scored with it.
    About half a minute at the default 10,000 parcels; poll GET /jobs/{job_id}. At most one per RETRAIN_EVERY (429)."""
    if not redis_client.set(RETRAIN_KEY, 1, nx=True, ex=RETRAIN_EVERY):
        wait = str(redis_client.ttl(RETRAIN_KEY))
        raise HTTPException(
            429, "The model was retrained in the last 10 minutes. Try again later.", {"Retry-After": wait}
        )
    return JobQueued(job_id=retrain.delay().id)


@router.get("/users")
def users(db: DB) -> list[UserOut]:
    """Everyone who can sign in, and their role (FR-12)."""
    return list(db.scalars(select(User).order_by(User.id)))
