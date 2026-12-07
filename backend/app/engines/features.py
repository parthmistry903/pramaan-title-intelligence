"""Bundle → one feature row for the risk model. The same function runs in training and in serving, so the two can
never drift apart (FR-6, ARCHITECTURE §9)."""

from collections import Counter
from datetime import date
from typing import get_args

from app.engines import chain, gaps
from app.schemas import Bundle, Flag, FlagCode

CODES: tuple[str, ...] = get_args(FlagCode)
FEATURES = [*CODES, "ror_holders", "value_inr", "district"]  # the model's columns, in this order


def findings(bundle: Bundle, today: date) -> tuple[list[Flag], float]:
    """Every flag the chain and gap engines raise, and the evidence completeness."""
    found = gaps.check(bundle, today)
    return chain.build(bundle, today).flags + found.flags, found.completeness


def row(bundle: Bundle, flags: list[Flag]) -> dict[str, float | str]:
    """How many flags of each code, how many people the RoR names, what the land is worth (what is at stake) and the
    district (its courts' caseload)."""
    counts = Counter(flag.code for flag in flags)
    return {code: counts[code] for code in CODES} | {
        "ror_holders": len(bundle.parcel.ror_holder_ids),
        "value_inr": float(bundle.parcel.value_inr),
        "district": bundle.parcel.district,
    }
