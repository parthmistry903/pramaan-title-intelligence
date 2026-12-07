"""risk.py: the output's shape, the abstain path, tiers, calibration, reason sentences, and TreeSHAP contributions that
add up to the model's margin (FR-6). The model is the one conftest trained on the test world."""

import math

import numpy as np
import xgboost as xgb
from sqlalchemy import select

from app.bundle import load_bundles
from app.config import ARTIFACTS_DIR, AS_OF
from app.db import SessionLocal
from app.engines import features, risk
from app.models import Parcel


def model() -> risk.Model:
    return risk.load(ARTIFACTS_DIR / "model.json")


def test_a_scored_parcel_has_a_probability_its_tier_and_up_to_five_reasons(make_bundle):
    [result] = risk.assess([make_bundle()], model(), AS_OF)
    assert 0 < result.probability < 1 and result.tier == risk.tier(result.probability)
    assert not result.abstained and result.completeness == 1.0 and result.model_version.startswith("v1-")
    sizes = [abs(reason.contribution) for reason in result.reasons]
    assert 1 <= len(sizes) <= risk.REASONS and min(sizes) >= risk.NEGLIGIBLE
    assert sizes == sorted(sizes, reverse=True)  # biggest first
    assert all(reason.text and reason.feature in features.FEATURES for reason in result.reasons)
    assert risk.assess([], model(), AS_OF) == []


def test_thin_evidence_abstains_with_unclear(make_bundle):
    def thin(data):  # CERSAI never searched and a deed without its mutation: two of the six checks missing
        data["parcel"]["cersai_checked"] = False
        data["mutations"].pop(0)

    [result] = risk.assess([make_bundle(thin)], model(), AS_OF)
    assert (result.tier, result.probability, result.abstained, result.reasons) == ("UNCLEAR", None, True, [])
    assert result.completeness < risk.ABSTAIN_BELOW


def test_tiers_split_at_15_and_40_percent():
    assert [risk.tier(p) for p in (0.149, 0.15, 0.399, 0.40)] == ["LOW", "MEDIUM", "MEDIUM", "HIGH"]


def test_calibration_removes_the_label_noise_and_keeps_the_order():
    plain = risk.Model(booster=None, version="v1-test", platt=(1.0, 0.0), label_noise=0.08)
    # A label rate of 0.08 + 0.84 × 0.2 = 0.248 means a true dispute rate of 0.2
    assert math.isclose(risk.calibrate(np.array([math.log(0.248 / 0.752)]), plain)[0], 0.2)
    p = risk.calibrate(np.linspace(-8, 8, 50), plain)
    assert np.all(np.diff(p) >= 0) and p.min() == risk.EDGE and p.max() == 1 - risk.EDGE


def test_a_present_flag_reads_as_its_own_detail_with_its_evidence(make_bundle):
    def unrelease(data):
        for charge in data["charges"]:
            charge["released_on"] = None

    bundle = make_bundle(unrelease)
    flags, _ = features.findings(bundle, AS_OF)
    reason = risk.reason("ACTIVE_CHARGE", 0.3, bundle, flags, features.row(bundle, flags))
    assert reason.text == f"{flags[0].detail} (and 1 more)"
    assert reason.evidence_ids == ["HVL-M-2016-00004", "CERSAI-400000000005"]
    absent = risk.reason("BROKEN_LINK", -0.2, bundle, flags, features.row(bundle, flags))
    assert (absent.text, absent.evidence_ids) == (risk.ABSENT["BROKEN_LINK"], [])


def test_shap_contributions_add_up_to_the_model_margin():
    with SessionLocal() as db:
        bundles = load_bundles(db, list(db.scalars(select(Parcel.id).limit(50))))
    rows = [features.row(bundle, features.findings(bundle, AS_OF)[0]) for bundle in bundles.values()]
    matrix = xgb.DMatrix(risk.frame(rows))
    booster = model().booster
    shap = booster.predict(matrix, pred_contribs=True)
    assert np.allclose(shap.sum(axis=1), booster.predict(matrix, output_margin=True), atol=1e-4)
