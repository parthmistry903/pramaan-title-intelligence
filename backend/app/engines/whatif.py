"""What-if cures (FR-10): the documents a seller could obtain, the flags each one resolves, and the parcel's risk and
bayana as if they were done. Pure: a bundle and the model in, plain data out; nothing is saved (ARCHITECTURE §9).

A cure is simulated by resolving its flags, not by rewriting the records: a late mutation stays late in the history,
but once the mutation is complete the records no longer carry that risk.
"""

from datetime import date

from app.engines import features, pricing, risk
from app.schemas import Bundle, Cure, CureName, Flag, FlagCode, Outlook, WhatIf

# Each cure: the document that does it, and the flags it resolves. Only flags a document can fix are here: a broken link,
# a flip, restricted land or a short history stay what they are.
CURES: dict[CureName, tuple[str, tuple[FlagCode, ...]]] = {
    "COMPLETE_MUTATION": ("Complete the mutation", ("MUTATION_LAG", "ROR_MISMATCH")),  # the ferfar updates the 7/12
    "DISCHARGE_CERSAI_LIEN": ("Discharge the CERSAI lien", ("LIEN_MISMATCH",)),
    "OBTAIN_RELEASE_DEED": ("Obtain the release deed", ("UNRELEASED_CHARGE", "ACTIVE_CHARGE")),
    "RECTIFY_ROR_AREA": ("Rectify the RoR area", ("AREA_VARIANCE",)),
    "ADD_HEIR_CONSENT": ("Add the missing heir's consent", ("EXCLUDED_HEIR",)),
}
TERM_YEARS = pricing.TERM_DAYS / 365  # the bayana is priced at a quote's default terms: strike = value, six months


def simulate(bundle: Bundle, model: risk.Model, cures: list[CureName], today: date) -> WhatIf:
    """The parcel as its records stand and as if `cures` were done: the cures that apply to it, the flags left, and the
    risk and bayana before and after."""
    flags, _ = features.findings(bundle, today)
    present = {flag.code for flag in flags}
    cured = {code for cure in cures for code in CURES[cure][1]}
    return WhatIf(
        available=[
            Cure(name=name, label=label, resolves=[code for code in codes if code in present])
            for name, (label, codes) in CURES.items()
            if present.intersection(codes)
        ],
        flags=[flag for flag in flags if flag.code not in cured],
        before=outlook(bundle, flags, model, today, set()),
        after=outlook(bundle, flags, model, today, cured),
    )


def outlook(bundle: Bundle, flags: list[Flag], model: risk.Model, today: date, cured: set[str]) -> Outlook:
    """The risk, and the bayana at the default terms, with the `cured` flags resolved: a lower risk and a shorter cure
    both raise what the land is worth today (§9)."""
    [result] = risk.assess([bundle], model, today, cured)
    months, _ = pricing.longest_cure(flag.code for flag in flags if flag.code not in cured)
    if result.probability is None:  # UNCLEAR: abstaining means a person decides, so no price either (§15)
        return Outlook(probability=None, tier=result.tier, cure_months=months, premium_inr=None)
    value = float(bundle.parcel.value_inr)
    spot = pricing.adjusted_spot(value, result.probability, months / 12)
    premium = pricing.crr_call(spot, value, TERM_YEARS)
    return Outlook(probability=result.probability, tier=result.tier, cure_months=months, premium_inr=premium)
