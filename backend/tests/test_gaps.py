"""Gap detector (FR-4): every gap rule has a failing case and a passing one at its boundary, each flag carries its
value and evidence, and evidence completeness counts the six checks. The clean bundle is CLEAN_BUNDLE in conftest.py."""

import pytest

from app.config import AS_OF
from app.engines import gaps


def mutation(b: dict, i: int, **changes) -> None:
    b["mutations"][i].update(changes)


def overlap(percent: float):
    zone = {"zone_id": 3, "kind": "FOREST", "name": "Wagholi Reserved Forest", "percent": percent}
    return lambda b: b["zone_overlaps"].append(zone)


CASES = {
    # name: (edit to the clean bundle, the gap flags expected)
    "clean records": (None, []),
    "CERSAI loan the EC never recorded": (lambda b: b["charges"].pop(0), ["LIEN_MISMATCH"]),
    "EC entry 40 days from the CERSAI one": (
        lambda b: b["charges"][0].update(created_on="2015-12-11"),
        ["LIEN_MISMATCH"],
    ),
    "EC entry 30 days from the CERSAI one": (lambda b: b["charges"][0].update(created_on="2015-12-21"), []),
    "EC entry from another lender": (lambda b: b["charges"][0].update(lender_id=6), ["LIEN_MISMATCH"]),
    "a loan only the EC records": (lambda b: b["charges"].pop(1), []),
    "12.5% inside a forest": (overlap(12.5), ["RESTRICTED_OVERLAP"]),
    "1% inside a forest": (overlap(1.0), []),
    "mutation 17 months after the deed": (lambda b: mutation(b, 2, entry_date="2016-10-20"), ["MUTATION_LAG"]),
    "mutation 11 months after the deed": (lambda b: mutation(b, 2, entry_date="2016-04-20"), []),
    "mutation still pending": (lambda b: mutation(b, 2, status="PENDING", entry_date=None), ["MUTATION_LAG"]),
    "mutation rejected": (lambda b: mutation(b, 2, status="REJECTED"), ["MUTATION_LAG"]),
    "no mutation record": (lambda b: b["mutations"].pop(0), []),
    "RoR still lists the sellers": (lambda b: b["parcel"].update(ror_holder_ids=[3, 4, 5]), ["ROR_MISMATCH"]),
    "RoR could not be read": (lambda b: b["parcel"].update(ror_holder_ids=[]), []),
    "RoR area 15% larger than the polygon": (lambda b: b["parcel"].update(recorded_area_sqm=11_500), ["AREA_VARIANCE"]),
    "RoR area 9% larger than the polygon": (lambda b: b["parcel"].update(recorded_area_sqm=10_900), []),
    "no polygon": (lambda b: (b["parcel"].update(geometry=None), b.update(polygon_area_sqm=None)), []),
}


@pytest.mark.parametrize("edit, expected", CASES.values(), ids=CASES.keys())
def test_rule(make_bundle, edit, expected):
    assert sorted(flag.code for flag in gaps.check(make_bundle(edit), AS_OF).flags) == expected


LAGS = {
    "17 months": ("2016-10-20", "CERTIFIED", "MEDIUM"),
    "23.7 months": ("2017-05-10", "CERTIFIED", "MEDIUM"),
    "25 months": ("2017-06-20", "CERTIFIED", "HIGH"),
    "pending for 11 years": (None, "PENDING", "HIGH"),
}


@pytest.mark.parametrize("entry_date, status, severity", LAGS.values(), ids=LAGS.keys())
def test_mutation_lag_is_high_after_24_months(make_bundle, entry_date, status, severity):
    [flag] = gaps.check(make_bundle(lambda b: mutation(b, 2, entry_date=entry_date, status=status)), AS_OF).flags
    assert (flag.severity, flag.evidence_ids) == (severity, ["HVL-2015-00003"])


def test_flags_carry_their_value_and_evidence(make_bundle):
    [variance] = gaps.check(make_bundle(lambda b: b["parcel"].update(recorded_area_sqm=11_500)), AS_OF).flags
    assert (variance.value, variance.evidence_ids) == (15.0, ["27002000012345"])
    [zone] = gaps.check(make_bundle(overlap(12.5)), AS_OF).flags
    assert (zone.value, zone.evidence_ids) == (12.5, ["ZONE-3"])
    [lien] = gaps.check(make_bundle(lambda b: b["charges"].pop(0)), AS_OF).flags
    assert (lien.value, lien.evidence_ids) == (2_000_000, ["CERSAI-400000000005"])


def test_completeness_counts_the_six_checks(make_bundle):
    assert gaps.check(make_bundle(), AS_OF).completeness == 1.0

    def thin(b: dict) -> None:
        b["parcel"]["cersai_checked"] = False
        b["mutations"].pop(0)

    def empty(b: dict) -> None:
        b.update(transfers=[], mutations=[])
        b["parcel"].update(geometry=None, ror_holder_ids=[])

    result = gaps.check(make_bundle(thin), AS_OF)
    assert (result.completeness, result.missing) == (0.667, ["a mutation for every deed", "CERSAI search"])
    result = gaps.check(make_bundle(empty), AS_OF)
    assert (result.completeness, result.missing) == (0.333, ["polygon", "RoR holders", "a deed", "30-year chain"])
