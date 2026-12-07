"""Dispute probability, tier and the five biggest reasons for a parcel, or UNCLEAR — ESCALATE when its evidence is too
thin to score (FR-6, ARCHITECTURE §9–§10). Pure: the model and the bundles come in, plain data goes out."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb

from app.engines import features
from app.schemas import Bundle, Flag, Reason, Risk

ABSTAIN_BELOW = 0.67  # evidence completeness under this (two or more of the six checks missing): no score (§9)
TIERS = {"MEDIUM": 0.15, "HIGH": 0.40}  # LOW < 0.15 ≤ MEDIUM < 0.40 ≤ HIGH (§9)
REASONS = 5
NEGLIGIBLE = 0.01  # log-odds: a smaller contribution moves the odds by under 1% and explains nothing
EDGE = 0.001  # probabilities stay within 0.1–99.9%: a score built from records is never certain

# A missing flag lowers the risk: what its absence says. A present flag speaks through its own `detail`.
ABSENT = {
    "BROKEN_LINK": "Every deed was signed by the owners the deed before it named",
    "EXCLUDED_HEIR": "No inheritance or partition leaves out a legal heir",
    "UNRELEASED_CHARGE": "No sale or gift happened while a loan was still active",
    "CIRCULAR_FLIP": "No owners got the parcel back within 5 years of giving it up",
    "RAPID_FLIP": "No two sales came within 180 days of each other",
    "ACTIVE_CHARGE": "No recorded loan is active today",
    "SHORT_HISTORY": "The deed chain covers the customary 30-year search",
    "LIEN_MISMATCH": "No CERSAI loan is missing from the EC",
    "RESTRICTED_OVERLAP": "The map polygon overlaps no forest, water buffer or government land",
    "MUTATION_LAG": "No mutation came more than 12 months after its deed",
    "ROR_MISMATCH": "No mismatch between the RoR (7/12) and the latest deed",
    "AREA_VARIANCE": "No area mismatch between the RoR and the map polygon",
}


@dataclass(frozen=True)
class Model:
    """A trained model as the scorer needs it (ml/train.py writes it)."""

    booster: xgb.Booster
    version: str
    platt: tuple[float, float]  # slope and intercept of the Platt fit on the calibration split
    label_noise: float  # the share of training labels that are wrong (§10)


def load(path: Path) -> Model:
    """The model file carries its version and calibration, so one file is the whole model."""
    booster = xgb.Booster(model_file=path)
    platt = (float(booster.attr("platt_a")), float(booster.attr("platt_b")))
    return Model(booster, booster.attr("model_version"), platt, float(booster.attr("label_noise")))


def frame(rows) -> pd.DataFrame:
    """Feature rows (dicts or a DataFrame) as the model's input table; XGBoost reads the district as a category."""
    return pd.DataFrame(rows, columns=features.FEATURES).astype({"district": "category"})


def calibrate(margin: np.ndarray, model: Model) -> np.ndarray:
    """The model's log-odds → the chance of a real dispute.

    Platt scaling learns how often the *label* says "disputed". Labels are wrong at a known rate ρ, which pulls every
    rate towards one half: label rate = ρ + (1 − 2ρ) × p. Solving for p removes that bias (§10)."""
    slope, intercept = model.platt
    label_rate = 1 / (1 + np.exp(-(slope * margin + intercept)))
    return np.clip((label_rate - model.label_noise) / (1 - 2 * model.label_noise), EDGE, 1 - EDGE)


def tier(probability: float) -> str:
    return "HIGH" if probability >= TIERS["HIGH"] else "MEDIUM" if probability >= TIERS["MEDIUM"] else "LOW"


def assess(bundles: list[Bundle], model: Model, today: date, cured: Collection[str] = ()) -> list[Risk]:
    """Score many parcels with one model call. Thin evidence abstains: UNCLEAR, no probability, no reasons. `cured`
    drops the flags of those codes first, as if a cure had resolved them (the what-if, FR-10)."""
    if not bundles:
        return []
    found = [features.findings(bundle, today) for bundle in bundles]
    found = [([flag for flag in flags if flag.code not in cured], completeness) for flags, completeness in found]
    rows = [features.row(bundle, flags) for bundle, (flags, _) in zip(bundles, found)]
    # TreeSHAP: one log-odds contribution per feature plus the bias (last column); each row sums to the margin
    shap = model.booster.predict(xgb.DMatrix(frame(rows)), pred_contribs=True)
    probabilities = calibrate(shap.sum(axis=1), model)
    results = []
    for bundle, (flags, completeness), row, contributions, p in zip(bundles, found, rows, shap, probabilities):
        base = {"completeness": completeness, "model_version": model.version}
        if completeness < ABSTAIN_BELOW:
            results.append(Risk(probability=None, tier="UNCLEAR", abstained=True, reasons=[], **base))
            continue
        biggest = np.argsort(-np.abs(contributions[:-1]), kind="stable")[:REASONS]
        reasons = [
            reason(features.FEATURES[i], float(contributions[i]), bundle, flags, row)
            for i in biggest
            if abs(contributions[i]) >= NEGLIGIBLE
        ]
        results.append(Risk(probability=round(float(p), 4), tier=tier(p), abstained=False, reasons=reasons, **base))
    return results


def reason(feature: str, contribution: float, bundle: Bundle, flags: list[Flag], row: dict) -> Reason:
    """One contribution as a plain sentence, citing the records behind it. The sentence states a fact; the sign of the
    contribution says which way it moved the estimate (a district or a value can do either, depending on the rest)."""
    evidence = []
    raises = contribution > 0
    if mine := [flag for flag in flags if flag.code == feature]:
        text = mine[0].detail + (f" (and {len(mine) - 1} more)" if len(mine) > 1 else "")
        evidence = list(dict.fromkeys(record for flag in mine for record in flag.evidence_ids))
    elif feature in ABSENT:
        text = ABSENT[feature]
    elif feature == "ror_holders":
        n = row[feature]
        text = f"The RoR (7/12) names {n} {'holder' if n == 1 else 'holders'}"
        text += ": every co-owner must agree to a sale" if raises and n > 1 else ""
        evidence = [bundle.parcel.ulpin]
    elif feature == "value_inr":
        text = f"Valued at {crore(row[feature])}" + (": valuable land is fought over more" if raises else "")
    else:  # district
        text = f"Located in {row[feature]} district"
    return Reason(feature=feature, contribution=round(contribution, 4), text=text, evidence_ids=evidence)


def crore(rupees: float) -> str:
    """₹12.9 crore or ₹45 lakh: how Indian buyers say land prices."""
    return f"₹{rupees / 1e7:.1f} crore" if rupees >= 1e7 else f"₹{rupees / 1e5:.0f} lakh"
