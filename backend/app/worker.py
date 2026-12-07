"""Celery app for slow work: scoring parcels, pricing options and whole sites, and retraining the model. Every task
retries with backoff, then lands in a dead-letter list (FR-6, FR-7, FR-9, NFR-2, NFR-3, NFR-6)."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

from celery import Celery, Task
from geoalchemy2 import Geography
from sqlalchemy import func, insert, select, update

from app.bundle import fingerprint, load_bundles
from app.config import ARTIFACTS_DIR, AS_OF, REDIS_URL, SEED
from app.db import SessionLocal, redis_client
from app.engines import chain, features, pricing, risk
from app.ml import train
from app.models import Parcel, RiskScore
from app.schemas import BasketQuote, Quote, Risk

DEAD_LETTER_KEY = "dead_letter"  # a Redis list; the admin page reads it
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
def quote_option(holder_id: int, parcel_id: int, strike_inr: str, expiry_date: str) -> dict:
    """Price a parcel's bayana for one buyer (FR-7): the lattice price is the premium, Monte Carlo checks it and the
    static DCF is the baseline. The quote keeps the score, flags and terms it came from; POST /options issues it."""
    with SessionLocal() as db:
        bundle = load_bundles(db, [parcel_id])[parcel_id]
        score = db.scalar(
            select(RiskScore).where(RiskScore.parcel_id == parcel_id).order_by(RiskScore.id.desc()).limit(1)
        )
    if score is None or score.probability is None:  # the route refuses these; the records changed in between
        raise ValueError(f"Parcel {parcel_id} has no risk probability to price with")
    flags, _ = features.findings(bundle, AS_OF)
    deeds = chain.in_order(bundle.transfers)
    # ponytail: co-owners share one seller account (the first current owner); pay each co-owner's share if settlement
    # must be per person
    seller = (deeds[-1].claimant_ids if deeds else bundle.parcel.ror_holder_ids)[0]
    value, strike, expiry = bundle.parcel.value_inr, Decimal(strike_inr), date.fromisoformat(expiry_date)
    years = (expiry - date.today()).days / 365
    price = pricing.price(float(value), score.probability, [flag.code for flag in flags], float(strike), years, SEED)
    quote = Quote(
        **dict(price),
        holder_id=holder_id,
        parcel_id=parcel_id,
        ulpin=bundle.parcel.ulpin,
        village=bundle.parcel.village,
        survey_no=bundle.parcel.survey_no,
        seller_party_id=seller,
        seller_name=bundle.parties[seller].name,
        value_inr=value,
        risk_probability=score.probability,
        model_version=score.model_version,
        strike_inr=strike,
        expiry_date=expiry,
        years=years,
        quoted_at=datetime.now(UTC),
    )
    return quote.model_dump(mode="json")


@celery_app.task
def quote_basket(parcel_ids: list[int], target_share: float, expiry_date: str) -> dict:
    """Price an option on a whole site (FR-9): the right to buy every parcel whose title clears, each at its value, if
    the cleared parcels cover the target share of the site's area; and the chance that they do. Basket Monte Carlo
    (pricing.basket_mc) with each parcel's risk probability; POST /assembly/quote has checked that each one has one."""
    area = func.ST_Area(Parcel.geom.cast(Geography))  # square metres on the WGS 84 spheroid
    with SessionLocal() as db:
        rows = db.execute(
            select(Parcel.value_inr, Parcel.risk_probability, area).where(Parcel.id.in_(parcel_ids)).order_by(Parcel.id)
        ).all()
    if len(rows) != len(parcel_ids) or any(probability is None for _, probability, _ in rows):
        raise ValueError(f"Parcels {parcel_ids} are not all scored")  # the route refuses these; records changed since
    values = [float(value) for value, _, _ in rows]
    expiry = date.fromisoformat(expiry_date)
    years = (expiry - date.today()).days / 365
    probabilities, areas = [p for _, p, _ in rows], [a for _, _, a in rows]
    premium, closes = pricing.basket_mc(values, values, probabilities, areas, target_share, years, SEED)
    quote = BasketQuote(
        parcel_ids=sorted(parcel_ids),
        target_share=target_share,
        expiry_date=expiry,
        years=years,
        value_inr=sum(values),
        premium_inr=premium,
        close_probability=closes,
        paths=pricing.PATHS,
        seed=SEED,
        quoted_at=datetime.now(UTC),
    )
    return quote.model_dump(mode="json")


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
