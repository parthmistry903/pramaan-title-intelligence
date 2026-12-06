"""Record gaps and evidence completeness: the RoR, the deeds, the EC, CERSAI and the map checked against each other
(FR-4, §9). A pure function of a Bundle; the polygon area and zone overlaps arrive in it, measured by PostGIS.
"""

from datetime import date

from app.engines.chain import SEARCH_YEARS, YEAR_DAYS, in_order, years_covered
from app.schemas import Bundle, Flag, Gaps

LIEN_MATCH_DAYS = 30  # an EC entry from the same lender this close to a CERSAI charge records the same loan
OVERLAP_PERCENT = 1.0  # more of the polygon than this inside a restricted zone is flagged
LAG_MONTHS, LAG_HIGH_MONTHS = 12, 24  # a mutation later than 12 months is MEDIUM, later than 24 HIGH
AREA_TOLERANCE = 0.10  # survey error: the RoR area may differ from the polygon's by this share
MONTH_DAYS = YEAR_DAYS / 12


def check(bundle: Bundle, today: date) -> Gaps:
    """Every gap rule of §9, plus the share of the six evidence checks that pass."""
    flags = (
        lien_mismatches(bundle)
        + restricted_overlaps(bundle)
        + mutation_lags(bundle, today)
        + ror_mismatch(bundle)
        + area_variance(bundle)
    )
    recorded = {mutation.registration_no for mutation in bundle.mutations}
    checks = {
        "polygon": bundle.parcel.geometry is not None,
        "RoR holders": bool(bundle.parcel.ror_holder_ids),
        "a deed": bool(bundle.transfers),
        "a mutation for every deed": all(deed.registration_no in recorded for deed in bundle.transfers),
        "CERSAI search": bundle.parcel.cersai_checked,
        f"{SEARCH_YEARS}-year chain": years_covered(bundle.transfers, today) >= SEARCH_YEARS,
    }
    completeness = round(sum(checks.values()) / len(checks), 3)
    return Gaps(flags=flags, completeness=completeness, missing=[name for name, ok in checks.items() if not ok])


def lien_mismatches(bundle: Bundle) -> list[Flag]:
    """LIEN_MISMATCH: a CERSAI charge with no EC entry from the same lender within 30 days; the EC misses the loan."""
    ec = [charge for charge in bundle.charges if charge.source == "EC"]
    flags = []
    for charge in bundle.charges:
        if charge.source == "CERSAI" and not any(
            entry.lender_id == charge.lender_id and abs((entry.created_on - charge.created_on).days) <= LIEN_MATCH_DAYS
            for entry in ec
        ):
            detail = f"CERSAI charge {charge.reference_no} has no matching EC entry from the same lender"
            flags.append(
                Flag(
                    code="LIEN_MISMATCH",
                    severity="HIGH",
                    value=float(charge.amount_inr),
                    detail=detail,
                    evidence_ids=[charge.reference_no],
                )
            )
    return flags


def restricted_overlaps(bundle: Bundle) -> list[Flag]:
    """RESTRICTED_OVERLAP: more than 1% of the polygon lies in a forest, a water buffer or government land."""
    return [
        Flag(
            code="RESTRICTED_OVERLAP",
            severity="HIGH",
            value=round(zone.percent, 1),
            detail=f"{zone.percent:.1f}% of the parcel lies in {zone.name}",
            evidence_ids=[f"ZONE-{zone.zone_id}"],
        )
        for zone in bundle.zone_overlaps
        if zone.percent > OVERLAP_PERCENT
    ]


def mutation_lags(bundle: Bundle, today: date) -> list[Flag]:
    """MUTATION_LAG: the revenue record caught up with a deed more than 12 months late, or has not yet."""
    recorded = {mutation.registration_no for mutation in bundle.mutations}
    flags = []
    for deed in in_order(bundle.transfers):
        if deed.registration_no not in recorded:
            continue  # no mutation record at all: completeness reports it instead
        entered = [
            mutation.entry_date
            for mutation in bundle.mutations
            if mutation.registration_no == deed.registration_no
            and mutation.status == "CERTIFIED"
            and mutation.entry_date
        ]
        months = (min(entered, default=today) - deed.deed_date).days / MONTH_DAYS  # pending: counted up to today
        if months > LAG_MONTHS:
            state = "was entered" if entered else "is still pending"
            detail = f"The mutation for {deed.registration_no} {state} {months:.0f} months after the deed"
            flags.append(
                Flag(
                    code="MUTATION_LAG",
                    severity="HIGH" if months > LAG_HIGH_MONTHS else "MEDIUM",
                    value=round(months, 1),
                    detail=detail,
                    evidence_ids=[deed.registration_no],
                )
            )
    return flags


def ror_mismatch(bundle: Bundle) -> list[Flag]:
    """ROR_MISMATCH: the RoR lists other holders than the latest deed's claimants (it was never updated)."""
    holders = set(bundle.parcel.ror_holder_ids)
    if not holders or not bundle.transfers:
        return []  # nothing to compare: completeness reports what is missing
    latest = in_order(bundle.transfers)[-1]
    if not (odd := holders ^ set(latest.claimant_ids)):
        return []
    detail = f"The RoR (7/12) lists other holders than the latest deed {latest.registration_no}"
    evidence = [bundle.parcel.ulpin, latest.registration_no]
    return [Flag(code="ROR_MISMATCH", severity="MEDIUM", value=len(odd), detail=detail, evidence_ids=evidence)]


def area_variance(bundle: Bundle) -> list[Flag]:
    """AREA_VARIANCE: the RoR area differs from the polygon's area by more than 10%."""
    if not (area := bundle.polygon_area_sqm):
        return []
    if (variance := abs(bundle.parcel.recorded_area_sqm - area) / area) <= AREA_TOLERANCE:
        return []
    detail = f"The RoR area differs from the map polygon's by {100 * variance:.0f}%"
    return [
        Flag(
            code="AREA_VARIANCE",
            severity="MEDIUM",
            value=round(100 * variance, 1),
            detail=detail,
            evidence_ids=[bundle.parcel.ulpin],
        )
    ]
