"""features.py: one deterministic row per bundle, in the model's column order, counting each flag code (FR-6)."""

from app.config import AS_OF
from app.engines import features


def features_of(bundle) -> dict:
    flags, _ = features.findings(bundle, AS_OF)
    return features.row(bundle, flags)


def test_a_clean_bundle_counts_no_flags_and_has_full_evidence(make_bundle):
    bundle = make_bundle()
    row = features_of(bundle)
    assert list(row) == features.FEATURES  # the model's columns, in order
    assert all(row[code] == 0 for code in features.CODES)
    assert (row["ror_holders"], row["value_inr"], row["district"]) == (1, 9_000_000, "Pune")
    assert features.findings(bundle, AS_OF)[1] == 1.0  # completeness


def test_each_flag_record_counts(make_bundle):
    def unrelease(data):  # the loan is still running: the EC and CERSAI each record it, so two flags (§9)
        for charge in data["charges"]:
            charge["released_on"] = None

    row = features_of(make_bundle(unrelease))
    assert row["ACTIVE_CHARGE"] == 2
    assert sum(row[code] for code in features.CODES) == 2


def test_the_same_bundle_always_gives_the_same_row(make_bundle):
    assert features_of(make_bundle()) == features_of(make_bundle())
