"""Title-chain engine (FR-2, FR-3): the clean chain raises nothing; every rule has a failing case and a passing one,
at its boundary where it has one. The clean chain is CLEAN_BUNDLE in conftest.py."""

import pytest

from app.config import AS_OF
from app.engines import chain


def deeds(b: dict) -> list[dict]:
    return b["transfers"]


def add_deed(b: dict, kind: str, day: str, executants: list[int], claimants: list[int]) -> None:
    """Add a deed after the 2015 sale, with its mutation and an updated RoR, so only the chain changes."""
    registration_no = f"HVL-{day[:4]}-00099"
    deed = {"registration_no": registration_no, "kind": kind, "deed_date": day}
    deeds(b).append(deed | {"executant_ids": executants, "claimant_ids": claimants})
    b["mutations"].append({"registration_no": registration_no, "status": "CERTIFIED", "entry_date": day})
    b["parcel"]["ror_holder_ids"] = claimants


def partition(day: str, claimants: list[int], heirs: list[int]):
    """Replace the 2006 inheritance with Sunil's partition among his children; the 2015 sale follows from it."""

    def edit(b: dict) -> None:
        deeds(b)[1].update(kind="PARTITION", deed_date=day, claimant_ids=claimants, heir_ids=heirs)
        deeds(b)[2]["executant_ids"] = claimants

    return edit


def loan(created: str, released: str | None):
    """Add a ₹9 lakh EC loan from the bank."""
    charge = {"reference_no": "HVL-M-2014-00042", "lender_id": 9, "source": "EC", "amount_inr": 900_000}
    return lambda b: b["charges"].append(charge | {"created_on": created, "released_on": released})


CASES = {
    # name: (edit to the clean bundle, the chain flags expected)
    "clean chain": (None, []),
    "a co-owner did not sign the sale": (lambda b: deeds(b)[2].update(executant_ids=[3, 4]), ["BROKEN_LINK"]),
    "someone who never owned it sold it": (lambda b: deeds(b)[2].update(executant_ids=[8]), ["BROKEN_LINK"]),
    "inheritance leaves out the daughter": (
        lambda b: (deeds(b)[1].update(claimant_ids=[3, 4]), deeds(b)[2].update(executant_ids=[3, 4])),
        ["EXCLUDED_HEIR"],
    ),
    "partition after 20 Dec 2004 leaves out the daughter": (partition("2006-07-01", [4], [4, 5]), ["EXCLUDED_HEIR"]),
    "partition on 20 Dec 2004 leaves out the daughter": (partition("2004-12-20", [4], [4, 5]), ["EXCLUDED_HEIR"]),
    "partition before 20 Dec 2004 needs only the sons": (partition("2004-12-19", [4], [4, 5]), []),
    "partition before 20 Dec 2004 leaves out a son": (partition("2003-06-01", [4], [4, 5, 7]), ["EXCLUDED_HEIR"]),
    "sold while a loan was active": (loan("2014-01-01", "2016-01-01"), ["UNRELEASED_CHARGE"]),
    "loan released on the day of the sale": (loan("2014-01-01", "2015-05-20"), []),
    "loan active only across the inheritance": (loan("2005-01-01", "2007-01-01"), []),
    "family buys it back 4 years later": (
        lambda b: add_deed(b, "SALE", "2019-06-01", [6], [3, 4, 5]),
        ["CIRCULAR_FLIP"],
    ),
    "family buys it back 6 years later": (lambda b: add_deed(b, "SALE", "2021-06-01", [6], [3, 4, 5]), []),
    "resold after 104 days": (lambda b: add_deed(b, "SALE", "2015-09-01", [6], [8]), ["RAPID_FLIP"]),
    "resold after exactly 180 days": (lambda b: add_deed(b, "SALE", "2015-11-16", [6], [8]), []),
    "gifted 104 days after the sale": (lambda b: add_deed(b, "GIFT", "2015-09-01", [6], [8]), []),
    "loan still running today": (
        lambda b: [charge.update(released_on=None) for charge in b["charges"]],
        ["ACTIVE_CHARGE", "ACTIVE_CHARGE"],
    ),
    "chain starts 27 years ago": (lambda b: deeds(b)[0].update(deed_date="1999-12-01"), ["SHORT_HISTORY"]),
    "no deeds at all": (lambda b: b.update(transfers=[], mutations=[]), ["SHORT_HISTORY"]),
}


@pytest.mark.parametrize("edit, expected", CASES.values(), ids=CASES.keys())
def test_rule(make_bundle, edit, expected):
    assert sorted(flag.code for flag in chain.build(make_bundle(edit), AS_OF).flags) == expected


def test_clean_chain_lists_owners_in_order(make_bundle):
    result = chain.build(make_bundle(lambda b: deeds(b).reverse()), AS_OF)  # input order does not matter
    assert result.owners == [[1], [2], [3, 4, 5], [6]]
    assert [deed.registration_no for deed in result.deeds] == ["HVL-1991-00001", "HVL-2006-00002", "HVL-2015-00003"]


def test_flags_carry_their_value_and_evidence(make_bundle):
    [broken] = chain.build(make_bundle(lambda b: deeds(b)[2].update(executant_ids=[3, 4])), AS_OF).flags
    assert (broken.severity, broken.value, broken.evidence_ids) == ("HIGH", 1, ["HVL-2006-00002", "HVL-2015-00003"])
    [heir] = chain.build(make_bundle(partition("2006-07-01", [4], [4, 5])), AS_OF).flags
    assert "Kavita Jadhav" in heir.detail and heir.evidence_ids == ["HVL-2006-00002"]
    [unreleased] = chain.build(make_bundle(loan("2014-01-01", "2016-01-01")), AS_OF).flags
    assert unreleased.value == 900_000 and unreleased.evidence_ids == ["HVL-M-2014-00042", "HVL-2015-00003"]
