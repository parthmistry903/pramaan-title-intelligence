"""ml/train.py: the same SEED gives the same model version, gold stays out of training, and the card holds every
metric of §16 for the model and both baselines and how often a cure raises a score; the worker's retrain task trains
and re-scores every parcel (FR-6, NFR-6)."""

import json

from sqlalchemy import func, select

from app.config import ARTIFACTS_DIR
from app.db import SessionLocal
from app.engines import risk
from app.ml import train
from app.models import Parcel, RiskScore
from app.worker import retrain


def test_same_seed_same_version_and_a_complete_card(tmp_path):
    card = train.run(tmp_path)
    assert card["model_version"] == json.loads((ARTIFACTS_DIR / "model_card.json").read_text())["model_version"]
    assert risk.load(tmp_path / "model.json").version == card["model_version"]
    assert json.loads((tmp_path / "model_card.json").read_text()) == card

    data = train.table()
    pool = data[~data.gold & (data.completeness >= risk.ABSTAIN_BELOW)]
    assert card["data"]["train"] + card["data"]["calibration"] == len(pool)  # gold and thin evidence left out
    assert card["data"]["gold_scored"] == len(data[data.gold & (data.completeness >= risk.ABSTAIN_BELOW)])

    metrics = card["metrics"]
    assert set(metrics) == {"xgboost", "xgboost_uncalibrated", "logistic_regression", "rule_checklist"}
    assert set(metrics["xgboost"]) == {"pr_auc", "recall_at_precision_90", "brier", "log_loss", "ece"}
    assert set(metrics["rule_checklist"]) == {"pr_auc", "recall_at_precision_90"}
    assert sum(b["count"] for b in card["reliability"]) == card["data"]["gold_scored"]
    assert card["coverage_curve"][0]["coverage"] == 1.0
    assert card["abstention"]["false_clear_abstaining"] <= card["abstention"]["false_clear_forced"]
    # The card measures how often curing raises a score (the trees are not monotone) and says so in its limitations
    cures = card["cures"]
    assert cures["lowered"] + cures["raised"] <= cures["parcels"] <= card["data"]["parcels"]
    assert card["limitations"][-1].startswith("Not monotone") and f"{cures['raised']:,}" in card["limitations"][-1]


def test_retrain_trains_the_same_model_and_scores_every_parcel_again():
    version = risk.load(ARTIFACTS_DIR / "model.json").version
    with SessionLocal() as db:
        parcels, logged = db.scalar(select(func.count(Parcel.id))), db.scalar(select(func.count(RiskScore.id)))
    result = retrain.apply().get()
    assert (result["model_version"], result["scored"]) == (version, parcels)  # same records, same model
    with SessionLocal() as db:
        assert db.scalar(select(func.count(RiskScore.id))) == logged + parcels
