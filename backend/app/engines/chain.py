"""Title chain and legal invariants: rebuilds who held the parcel and when, and flags what breaks (FR-2, FR-3, §9).

A pure function of a Bundle: no HTTP, no database. `today` is passed in, so results never depend on the clock.
"""

import itertools
from datetime import date

from app.schemas import Bundle, Chain, ChargeIn, Flag, PartyOut, TransferIn

YEAR_DAYS = 365.25
SEARCH_YEARS = 30  # the customary title-search period
CIRCULAR_YEARS = 5  # the same owners back within this many years is a circular flip
RAPID_DAYS = 180  # two sales closer than this are a rapid flip
# From this day a partition must include daughters as coparceners (Hindu Succession (Amendment) Act 2005, s. 6,
# which leaves partitions made before 20 Dec 2004 alone); before it, only the sons had to be included.
DAUGHTERS_FROM = date(2004, 12, 20)


def in_order(deeds: list[TransferIn]) -> list[TransferIn]:
    """Oldest first; the registration number breaks ties between deeds of the same day."""
    return sorted(deeds, key=lambda deed: (deed.deed_date, deed.registration_no))


def years_covered(deeds: list[TransferIn], today: date) -> float:
    """How far back the deed chain reaches (0 when there are no deeds)."""
    oldest = min((deed.deed_date for deed in deeds), default=today)
    return (today - oldest).days / YEAR_DAYS


def active_on(charge: ChargeIn, day: date) -> bool:
    """Was the loan registered before `day` and not yet released on it?"""
    return charge.created_on < day and (charge.released_on is None or charge.released_on > day)


def build(bundle: Bundle, today: date) -> Chain:
    """Rebuild the chain and check every chain rule of §9."""
    deeds = in_order(bundle.transfers)
    owners = [deeds[0].executant_ids, *(deed.claimant_ids for deed in deeds)] if deeds else []
    flags = (
        broken_links(deeds)
        + excluded_heirs(deeds, bundle.parties)
        + unreleased_charges(deeds, bundle.charges)
        + circular_flips(deeds, owners)
        + rapid_flips(deeds)
        + active_charges(bundle, today)
        + short_history(deeds, today)
    )
    return Chain(owners=owners, deeds=deeds, flags=flags)


def broken_links(deeds: list[TransferIn]) -> list[Flag]:
    """BROKEN_LINK: everyone a deed gave the parcel to must sign the next deed (compared as sets)."""
    flags = []
    for before, deed in itertools.pairwise(deeds):
        if odd := set(deed.executant_ids) ^ set(before.claimant_ids):
            detail = f"{deed.registration_no} was signed by other people than the owners {before.registration_no} named"
            evidence = [before.registration_no, deed.registration_no]
            flags.append(
                Flag(code="BROKEN_LINK", severity="HIGH", value=len(odd), detail=detail, evidence_ids=evidence)
            )
    return flags


def excluded_heirs(deeds: list[TransferIn], parties: dict[int, PartyOut]) -> list[Flag]:
    """EXCLUDED_HEIR: an inheritance must pass to every heir; a partition must include every coparcener."""
    flags = []
    for deed in deeds:
        if deed.kind == "INHERITANCE" or (deed.kind == "PARTITION" and deed.deed_date >= DAUGHTERS_FROM):
            required = set(deed.heir_ids)
        elif deed.kind == "PARTITION":
            required = {heir for heir in deed.heir_ids if parties[heir].gender == "M"}
        else:
            continue
        if left_out := sorted(required - set(deed.claimant_ids)):
            names = ", ".join(parties[heir].name for heir in left_out)
            detail = f"{deed.kind.capitalize()} {deed.registration_no} leaves out the legal heir(s) {names}"
            flags.append(
                Flag(
                    code="EXCLUDED_HEIR",
                    severity="HIGH",
                    value=len(left_out),
                    detail=detail,
                    evidence_ids=[deed.registration_no],
                )
            )
    return flags


def unreleased_charges(deeds: list[TransferIn], charges: list[ChargeIn]) -> list[Flag]:
    """UNRELEASED_CHARGE: a loan was still active when a later sale or gift transferred the parcel."""
    transfers_out = [deed for deed in deeds if deed.kind in ("SALE", "GIFT")]
    flags = []
    for charge in charges:
        if deed := next((deed for deed in transfers_out if active_on(charge, deed.deed_date)), None):
            detail = f"Charge {charge.reference_no} was still active when {deed.registration_no} transferred the parcel"
            evidence = [charge.reference_no, deed.registration_no]
            flags.append(
                Flag(
                    code="UNRELEASED_CHARGE",
                    severity="HIGH",
                    value=float(charge.amount_inr),
                    detail=detail,
                    evidence_ids=evidence,
                )
            )
    return flags


def circular_flips(deeds: list[TransferIn], owners: list[list[int]]) -> list[Flag]:
    """CIRCULAR_FLIP: the same owner set gets the parcel back within 5 years of giving it up."""
    flags = []
    for i, gave_up in enumerate(owners):
        # owners[i] gave the parcel up by deeds[i]; owners[j] got it by deeds[j - 1]. j = i + 1 would be a deed to
        # themselves (co-owners partitioning, say), which is not holding the parcel twice.
        for j in range(i + 2, len(owners)):
            if set(owners[j]) != set(gave_up):
                continue
            years = (deeds[j - 1].deed_date - deeds[i].deed_date).days / YEAR_DAYS
            if years < CIRCULAR_YEARS:
                gave, got = deeds[i].registration_no, deeds[j - 1].registration_no
                detail = f"The owners who gave the parcel up by {gave} got it back {years:.1f} years later by {got}"
                flags.append(
                    Flag(
                        code="CIRCULAR_FLIP",
                        severity="MEDIUM",
                        value=round(years, 1),
                        detail=detail,
                        evidence_ids=[gave, got],
                    )
                )
    return flags


def rapid_flips(deeds: list[TransferIn]) -> list[Flag]:
    """RAPID_FLIP: two sales less than 180 days apart."""
    sales = [deed for deed in deeds if deed.kind == "SALE"]
    flags = []
    for first, second in itertools.pairwise(sales):
        if (days := (second.deed_date - first.deed_date).days) < RAPID_DAYS:
            detail = f"Sold twice within {days} days ({first.registration_no}, {second.registration_no})"
            evidence = [first.registration_no, second.registration_no]
            flags.append(Flag(code="RAPID_FLIP", severity="MEDIUM", value=days, detail=detail, evidence_ids=evidence))
    return flags


def active_charges(bundle: Bundle, today: date) -> list[Flag]:
    """ACTIVE_CHARGE: a loan is active today, a disclosed encumbrance."""
    flags = []
    for charge in bundle.charges:
        if active_on(charge, today):
            detail = f"Charge {charge.reference_no} from {bundle.parties[charge.lender_id].name} is still active"
            flags.append(
                Flag(
                    code="ACTIVE_CHARGE",
                    severity="LOW",
                    value=float(charge.amount_inr),
                    detail=detail,
                    evidence_ids=[charge.reference_no],
                )
            )
    return flags


def short_history(deeds: list[TransferIn], today: date) -> list[Flag]:
    """SHORT_HISTORY: the chain reaches back less than the customary 30-year search period."""
    years = years_covered(deeds, today)
    if years >= SEARCH_YEARS:
        return []
    detail = f"The deed chain covers {years:.1f} years, less than the customary {SEARCH_YEARS}-year search"
    evidence = [deeds[0].registration_no] if deeds else []
    return [Flag(code="SHORT_HISTORY", severity="LOW", value=round(years, 1), detail=detail, evidence_ids=evidence)]
