"""Trains the risk model (FR-6, NFR-6, ARCHITECTURE §10): hold out the gold set, split the rest into train and
calibration, fit two baselines and XGBoost + Platt scaling, measure them all on gold and write the model card.

`python -m app.ml.train` runs it, and so do the seed (when no model exists yet) and the worker's `retrain` task. Every
choice below was fixed by cross-validation on training parcels before gold was first scored (PLAN.md, P4).
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, precision_recall_curve
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sqlalchemy import select

from app.bundle import load_bundles
from app.config import ARTIFACTS_DIR, AS_OF, SEED
from app.data.generator import LABEL_NOISE  # the label source's documented error rate (§10)
from app.db import SessionLocal
from app.engines import features, risk, whatif
from app.models import Label

# Fixed hyper-parameters: the best of three common settings in 5-fold cross-validation on training parcels
PARAMS = {
    "n_estimators": 300,
    "max_depth": 3,  # a tree can combine three facts, e.g. a defect on valuable land in a busy district
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "min_child_weight": 5,  # no leaf for a handful of parcels
}
POINTS = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}  # the rule-checklist baseline: a severity-weighted flag count
PRECISION = 0.90  # recall is reported at this precision (§16)
BINS = 15  # calibration bins, for the ECE and the reliability diagram
COVERAGES = [1.0, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.65, 0.6, 0.55, 0.5]
DRIFT_BINS = 10  # deciles of the training parcels' scores: the admin page measures drift against them (NFR-12)
CURABLE = sorted({code for _, codes in whatif.CURES.values() for code in codes})  # the flags a cure resolves (§9)
INTENDED_USE = (
    "Ranks land parcels by the chance that their title ends in a dispute, so an analyst knows which records to check "
    "first and a buyer knows when to bring in an advocate. Decision support for a person, never a title opinion."
)
LIMITATIONS = [
    "Trained and tested on synthetic parcels: the outcomes come from a documented simulation, not from court records.",
    "The model sees only what the records show: a forged signature or an unregistered family deal is invisible to it.",
    "Training labels are 8% wrong; calibration corrects for that rate and assumes it is the same for every parcel.",
    "Parcels with thin evidence (two or more of the six checks missing) are never scored: they go to an advocate.",
    "Gold metrics come from about 400 parcels, so each carries a sampling error of a few points.",
]


def table() -> pd.DataFrame:
    """One row per labelled parcel, in ULPIN order: its features, checklist score, completeness, label and gold mark."""
    with SessionLocal() as db:
        labels = {label.parcel_id: label for label in db.scalars(select(Label))}
        bundles = load_bundles(db, list(labels))
    rows = []
    for parcel_id, bundle in bundles.items():
        flags, completeness = features.findings(bundle, AS_OF)
        rows.append(
            {"ulpin": bundle.parcel.ulpin}
            | features.row(bundle, flags)
            | {
                "checklist": sum(POINTS[flag.severity] for flag in flags),
                "completeness": completeness,
                "disputed": int(labels[parcel_id].disputed),
                "gold": labels[parcel_id].is_gold,
            }
        )
    return pd.DataFrame(rows).sort_values("ulpin", ignore_index=True)


def run(out: Path = ARTIFACTS_DIR) -> dict:
    """Train, evaluate on gold, write model.json and model_card.json into `out` and return the card."""
    data = table()
    # The same SEED gives the same records, labels and parameters, so the same version (§10)
    digest = hashlib.sha256((data.to_csv(index=False) + json.dumps(PARAMS | {"seed": SEED})).encode()).hexdigest()
    version = f"v1-{digest[:8]}"
    scored = data.completeness >= risk.ABSTAIN_BELOW  # thin evidence is never scored, so it is not trained on either
    pool = data[scored & ~data.gold]
    train, cal = train_test_split(pool, test_size=0.2, stratify=pool.disputed, random_state=SEED)

    booster = xgb.XGBClassifier(**PARAMS, random_state=SEED).fit(risk.frame(train), train.disputed).get_booster()

    def margin(part: pd.DataFrame) -> np.ndarray:
        return booster.predict(xgb.DMatrix(risk.frame(part)), output_margin=True)

    platt = LogisticRegression(C=np.inf).fit(margin(cal).reshape(-1, 1), cal.disputed)  # C=inf: no penalty
    slope, intercept = float(platt.coef_[0, 0]), float(platt.intercept_[0])
    model = risk.Model(booster, version, (slope, intercept), LABEL_NOISE)

    # Baseline: logistic regression on the same features (district one-hot, value in log scale, as a linear model needs)
    linear = pd.get_dummies(
        data[features.FEATURES].assign(value_inr=np.log10(data.value_inr)), columns=["district"], dtype=float
    )
    logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    logistic.fit(linear.loc[train.index], train.disputed)

    # Gold, used here only: the parcels the model scores, then all of them for abstention
    gold = data[data.gold]
    checked = gold[gold.completeness >= risk.ABSTAIN_BELOW]
    truth = checked.disputed.to_numpy()
    calibrated = risk.calibrate(margin(checked), model)
    metrics = {
        "xgboost": scores(truth, calibrated),
        "xgboost_uncalibrated": scores(truth, 1 / (1 + np.exp(-margin(checked)))),
        "logistic_regression": scores(truth, logistic.predict_proba(linear.loc[checked.index])[:, 1]),
        "rule_checklist": scores(truth, checked.checklist.to_numpy(), probabilities=False),
    }

    # The trees are not monotone (§9): resolving a flag can raise a parcel's score. Measured on every scored parcel a cure
    # applies to, with all its cures done (each resolves its flags, as the what-if does), on scores rounded as served
    curable = data[scored & (data[CURABLE] > 0).any(axis=1)]
    before = np.round(risk.calibrate(margin(curable), model), 4)
    after = np.round(risk.calibrate(margin(curable.assign(**dict.fromkeys(CURABLE, 0))), model), 4)
    cures = {"parcels": len(curable), "lowered": int((after < before).sum()), "raised": int((after > before).sum())}
    monotone = (
        f"Not monotone: doing every cure that applies lowers the score of {cures['lowered']:,} of the "
        f"{cures['parcels']:,} scored parcels with a curable flag, but raises it slightly on {cures['raised']:,} "
        f"({cures['raised'] / max(cures['parcels'], 1):.1%}). The trees learned from noisy labels and are not forced to "
        "treat every flag as risk; the what-if panel says so when it happens."
    )

    card = {
        "model_version": version,
        "seed": SEED,
        "records_as_of": AS_OF.isoformat(),
        "intended_use": INTENDED_USE,
        "limitations": [*LIMITATIONS, monotone],
        "cures": cures,
        "features": features.FEATURES,
        "params": PARAMS,
        "calibration": {"platt_slope": slope, "platt_intercept": intercept, "label_noise": LABEL_NOISE},
        "tiers": risk.TIERS,
        "data": {
            "parcels": len(data),
            "train": len(train),
            "calibration": len(cal),
            "gold": len(gold),
            "gold_scored": len(checked),
            "gold_disputed": int(truth.sum()),
            "abstained": int((~scored).sum()),
        },
        "metrics": metrics,
        "reliability": reliability(truth, calibrated),
        **abstention(gold, risk.calibrate(margin(gold), model)),
        "drift_reference": drift_reference(risk.calibrate(margin(pool), model)),
    }

    out.mkdir(parents=True, exist_ok=True)
    booster.set_attr(model_version=version, platt_a=str(slope), platt_b=str(intercept), label_noise=str(LABEL_NOISE))
    replace(out / "model.json", booster.save_model)
    replace(out / "model_card.json", lambda path: path.write_text(json.dumps(card, indent=2)))
    return card


def scores(truth: np.ndarray, score: np.ndarray, probabilities: bool = True) -> dict:
    """PR-AUC and recall at 90% precision for any ranking; Brier, log-loss and ECE for probabilities too."""
    precision, recall, _ = precision_recall_curve(truth, score)
    result = {
        "pr_auc": average_precision_score(truth, score),
        "recall_at_precision_90": recall[precision >= PRECISION].max(),  # the last point (precision 1, recall 0) counts
    }
    if probabilities:
        result |= {
            "brier": brier_score_loss(truth, score),
            "log_loss": log_loss(truth, score),
            "ece": ece(truth, score),
        }
    return {name: round(float(value), 6) for name, value in result.items()}  # 6 places: the page rounds once, not twice


def ece(truth: np.ndarray, p: np.ndarray) -> float:
    """Expected calibration error: each bin's gap between prediction and outcome, weighted by the bin's size."""
    return sum(b["count"] * abs(b["predicted"] - b["observed"]) for b in reliability(truth, p)) / len(truth)


def reliability(truth: np.ndarray, p: np.ndarray) -> list[dict]:
    """Equal-width bins of predicted probability: the mean prediction against the observed rate in each."""
    which = np.minimum((p * BINS).astype(int), BINS - 1)
    return [
        {
            "predicted": round(float(p[which == b].mean()), 4),
            "observed": round(float(truth[which == b].mean()), 4),
            "count": int((which == b).sum()),
        }
        for b in range(BINS)
        if (which == b).any()
    ]


def abstention(gold: pd.DataFrame, p: np.ndarray) -> dict:
    """Forced prediction on every gold parcel against abstaining on thin evidence (§16), and the accuracy as the
    least confident predictions are set aside (the coverage curve)."""
    truth = gold.disputed.to_numpy()
    covered = (gold.completeness >= risk.ABSTAIN_BELOW).to_numpy()
    false_clear = (p < risk.TIERS["MEDIUM"]) & (truth == 1)  # shown LOW ("clear") but disputed
    correct = (p >= 0.5) == truth
    confident_first = np.argsort(-np.abs(p - 0.5), kind="stable")
    return {
        "abstention": {
            "coverage": round(float(covered.mean()), 4),
            "false_clear_forced": int(false_clear.sum()),
            "false_clear_abstaining": int((false_clear & covered).sum()),
            "accuracy_forced": round(float(correct.mean()), 4),
            "accuracy_abstaining": round(float(correct[covered].mean()), 4),
        },
        "coverage_curve": [
            {"coverage": c, "accuracy": round(float(correct[confident_first[: round(c * len(p))]].mean()), 4)}
            for c in COVERAGES
        ],
    }


def drift_reference(p: np.ndarray) -> dict:
    """The training parcels' scores as deciles: the bin edges and the share in each bin (about a tenth). Drift compares
    the scores parcels carry today with these."""
    edges = [round(float(edge), 6) for edge in np.quantile(p, np.linspace(0, 1, DRIFT_BINS + 1)[1:-1])]
    return {"edges": edges, "expected": [round(float(share), 6) for share in shares(p, edges)]}


def shares(p: np.ndarray, edges: list[float]) -> np.ndarray:
    """The share of the scores in each bin: below the first edge, between each pair of edges, from the last one up."""
    return np.bincount(np.searchsorted(edges, p, side="right"), minlength=len(edges) + 1) / len(p)


def replace(path: Path, write) -> None:
    """Write beside `path`, then rename over it: a scorer never reads half a file."""
    temporary = path.with_suffix(".tmp" + path.suffix)  # keeps .json last: XGBoost picks its format from it
    write(temporary)
    temporary.replace(path)


if __name__ == "__main__":
    card = run()
    print(f"train: {card['model_version']} on {card['data']['train']} parcels; on gold:")
    for name, values in card["metrics"].items():
        print(f"  {name:21s} " + "  ".join(f"{metric} {value}" for metric, value in values.items()))
