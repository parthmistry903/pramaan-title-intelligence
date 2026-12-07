"""whatif.py: which cures apply to a parcel, the flags they resolve, and its risk and bayana before and after them
(FR-10). The model is the one conftest trained on the test world, except where a cure must move it: there conftest's
flag_model, which has learned that the two flags below raise the risk."""

from app.config import ARTIFACTS_DIR, AS_OF
from app.engines import pricing, risk, whatif


def model() -> risk.Model:
    return risk.load(ARTIFACTS_DIR / "model.json")


def late_mutation_and_hidden_loan(data):
    """The 2006 inheritance reached the RoR 31 months late, and CERSAI records a 2017 loan the EC never shows."""
    data["mutations"][1]["entry_date"] = "2009-02-01"
    hidden = {"reference_no": "CERSAI-400000000099", "lender_id": 9, "source": "CERSAI", "amount_inr": 3_000_000}
    data["charges"].append(hidden | {"created_on": "2017-06-01", "released_on": "2018-06-01"})


def test_only_the_cures_for_flags_on_the_parcel_are_offered(make_bundle):
    result = whatif.simulate(make_bundle(late_mutation_and_hidden_loan), model(), [], AS_OF)
    assert [(cure.name, cure.resolves) for cure in result.available] == [
        ("COMPLETE_MUTATION", ["MUTATION_LAG"]),  # not ROR_MISMATCH: this parcel has none
        ("DISCHARGE_CERSAI_LIEN", ["LIEN_MISMATCH"]),
    ]
    assert result.before == result.after  # no cure chosen: the parcel as its records stand
    clean = whatif.simulate(make_bundle(), model(), [], AS_OF)
    assert clean.available == [] and clean.flags == []


def test_a_cure_resolves_its_flags_and_leaves_the_others(make_bundle):
    result = whatif.simulate(make_bundle(late_mutation_and_hidden_loan), model(), ["DISCHARGE_CERSAI_LIEN"], AS_OF)
    assert [flag.code for flag in result.flags] == ["MUTATION_LAG"]


def test_curing_lowers_the_risk_shortens_the_cure_and_raises_the_bayana(make_bundle, flag_model):
    bundle = make_bundle(late_mutation_and_hidden_loan)
    one = whatif.simulate(bundle, flag_model, ["DISCHARGE_CERSAI_LIEN"], AS_OF)
    result = whatif.simulate(bundle, flag_model, ["COMPLETE_MUTATION", "DISCHARGE_CERSAI_LIEN"], AS_OF)
    before, after = result.before, result.after
    assert before.probability > one.after.probability > after.probability and result.flags == []
    assert (before.cure_months, after.cure_months) == (3, 0)  # the longest cure: a late mutation, 3 months (§9)
    assert after.premium_inr > before.premium_inr
    value = float(bundle.parcel.value_inr)  # the bayana at a quote's default terms: strike = value, six months
    spot = pricing.adjusted_spot(value, before.probability, 3 / 12)
    assert before.premium_inr == pricing.crr_call(spot, value, pricing.TERM_DAYS / 365)


def test_a_cured_parcel_scores_exactly_like_one_without_those_flags(make_bundle, flag_model):
    curable = {"MUTATION_LAG", "LIEN_MISMATCH"}
    [flagged] = risk.assess([make_bundle(late_mutation_and_hidden_loan)], flag_model, AS_OF)
    [cured] = risk.assess([make_bundle(late_mutation_and_hidden_loan)], flag_model, AS_OF, curable)
    [clean] = risk.assess([make_bundle()], flag_model, AS_OF)
    assert flagged.probability > cured.probability == clean.probability  # the model sees the same feature row


def test_a_parcel_too_thin_to_score_is_not_priced_before_or_after(make_bundle):
    def thin(data):  # CERSAI never searched and a deed without its mutation: no score (§9)
        late_mutation_and_hidden_loan(data)
        data["parcel"]["cersai_checked"] = False
        data["mutations"].pop(0)

    result = whatif.simulate(make_bundle(thin), model(), ["COMPLETE_MUTATION"], AS_OF)
    for outlook in (result.before, result.after):
        assert (outlook.tier, outlook.probability, outlook.premium_inr) == ("UNCLEAR", None, None)
