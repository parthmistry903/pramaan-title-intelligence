"""Celery app for slow work: scoring parcels and retraining the model. Every task retries with backoff, then lands in a
dead-letter list (FR-6, NFR-2, NFR-3, NFR-6)."""

import json
from datetime import UTC, datetime

from celery import Celery, Task
from sqlalchemy import insert, select, update

from app.bundle import fingerprint, load_bundles
from app.config import ARTIFACTS_DIR, AS_OF, REDIS_URL
from app.db import SessionLocal, redis_client
from app.engines import risk
from app.ml import train
from app.models import Parcel, RiskScore
from app.schemas import Risk

DEAD_LETTER_KEY = "dead_letter"  # a Redis list; the admin page reads it (P6)
PARCEL_CACHE = "parcel:{}"  # GET /parcels/{id} caches its answer here; a new score deletes it (cache-aside)


class RetryingTask(Task):
    """Default for every task: up to 3 retries with exponential backoff, then the dead-letter list."""

    autoretry_for = (Exception,)
    max_retries = 3
    retry_backoff = 2  # waits up to 2, 4, then 8 seconds (random jitter spreads retries out)
    retry_backoff_max = 60

    def on_failure(self, exc, task_id, args, kwargs, einfo) -> None:
        # Celery calls this once, after the final attempt has failed (retries call on_retry instead)
        entry = {"task": self.name, "task_id": task_id, "args": args, "kwargs": kwargs, "error": repr(exc)}
        entry["failed_at"] = datetime.now(UTC).isoformat()
        redis_client.lpush(DEAD_LETTER_KEY, json.dumps(entry, default=str))


celery_app = Celery("pramaan", broker=REDIS_URL, backend=REDIS_URL, task_cls=RetryingTask)
celery_app.conf.broker_connection_retry_on_startup = True  # wait for Redis at boot instead of crashing


@celery_app.task
def ping() -> str:
    """Proves the worker runs tasks; the tests and the worker healthcheck use it."""
    return "pong"


@celery_app.task
def score_parcel(parcel_id: int) -> dict:
    """A fresh score for one parcel: its probability, tier and reasons, or UNCLEAR (FR-6)."""
    return score_parcels([parcel_id])[0].model_dump(mode="json")


@celery_app.task
def retrain() -> dict:
    """Train a new model from the labelled records, then score every parcel with it (NFR-6)."""
    card = train.run()
    with SessionLocal() as db:
        parcel_ids = list(db.scalars(select(Parcel.id).order_by(Parcel.id)))
    score_parcels(parcel_ids)
    return {"model_version": card["model_version"], "metrics": card["metrics"], "scored": len(parcel_ids)}


def score_parcels(parcel_ids: list[int]) -> list[Risk]:
    """Score the parcels with the current model, log each prediction with its version and input hash, and refresh
    their map summary (FR-6, NFR-6). The seed and both tasks above use it."""
    model = risk.load(ARTIFACTS_DIR / "model.json")  # read each time, so a retrained model is used at once
    with SessionLocal.begin() as db:
        bundles = load_bundles(db, parcel_ids)
        if missing := sorted(set(parcel_ids) - set(bundles)):
            raise LookupError(f"No parcel with ID {missing}")
        results = risk.assess([bundles[i] for i in parcel_ids], model, AS_OF)
        rows = [
            r.model_dump() | {"parcel_id": i, "input_hash": fingerprint(bundles[i])}
            for i, r in zip(parcel_ids, results)
        ]
        db.execute(insert(RiskScore), rows)
        summaries = [
            {"id": i, "risk_probability": r.probability, "risk_tier": r.tier} for i, r in zip(parcel_ids, results)
        ]
        db.execute(update(Parcel), summaries)
    # After the commit, so the next read caches the new score
    redis_client.delete(*(PARCEL_CACHE.format(parcel_id) for parcel_id in parcel_ids))
    return results
