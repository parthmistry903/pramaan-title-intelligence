"""The model card: metrics against the baselines, calibration, abstention, intended use and limits (NFR-6, §10)."""

import json

from fastapi import APIRouter, Depends, HTTPException

from app.config import ARTIFACTS_DIR
from app.security import current_user

router = APIRouter(prefix="/model", tags=["model"], dependencies=[Depends(current_user)])


@router.get("/card")
def card() -> dict:
    """The card ml/train.py wrote with the current model."""
    path = ARTIFACTS_DIR / "model_card.json"
    if not path.exists():
        raise HTTPException(404, "No model has been trained yet")
    return json.loads(path.read_text())
