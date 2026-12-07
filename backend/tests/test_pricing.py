"""Pricing engine: the lattice and Monte Carlo agree within 2% over a grid of inputs and match the closed form; the price
rises as risk falls; risk, cure delay and the static DCF follow §9; a basket closes only at its target (FR-7, FR-9)."""

import itertools
import math
import time

import pytest

from app.engines import pricing

V = 20_000_000  # ₹2 crore, about the median parcel
SEED = 42  # the app's default SEED, which quotes use

# Every kind of quote: risk from clean to grave, cures from none to the longest, strikes across the allowed band (0.5–2
# times the value) and terms from one month to two years
GRID = list(itertools.product([0.02, 0.2, 0.5, 0.8], [0, 3, 12, 18], [0.5, 0.8, 1.0, 1.5, 2.0], [1 / 12, 0.5, 2.0]))


def black_scholes(spot: float, strike: float, years: float) -> float:
    """The closed-form price of the same call: an independent check that both methods price the right thing."""

    def normal(x: float) -> float:
        return (1 + math.erf(x / math.sqrt(2))) / 2

    d1 = (math.log(spot / strike) + (pricing.RATE + pricing.VOLATILITY**2 / 2) * years) / (
        pricing.VOLATILITY * math.sqrt(years)
    )
    d2 = d1 - pricing.VOLATILITY * math.sqrt(years)
    return spot * normal(d1) - strike * math.exp(-pricing.RATE * years) * normal(d2)


@pytest.mark.parametrize("probability, cure_months, strike, years", GRID)
def test_lattice_and_monte_carlo_agree_within_two_percent(probability, cure_months, strike, years):
    spot = pricing.adjusted_spot(V, probability, cure_months / 12)
    lattice = pricing.crr_call(spot, strike * V, years)
    monte_carlo, _ = pricing.mc_call(spot, strike * V, years, SEED)
    if lattice >= 0.01 * V:  # a real price: within 2% of each other (FR-7), and the lattice of the closed form
        assert abs(monte_carlo - lattice) <= 0.02 * lattice
        assert abs(lattice - black_scholes(spot, strike * V, years)) <= 0.01 * lattice
    else:  # all but worthless, where a relative gap means nothing: the gap must be negligible beside the value
        assert abs(monte_carlo - lattice) <= 0.0005 * V


@pytest.mark.parametrize("codes, strike", [([], 1.0), ([], 0.8), (["BROKEN_LINK"], 1.0), (["RESTRICTED_OVERLAP"], 0.6)])
def test_the_price_strictly_rises_as_risk_falls(codes, strike):
    prices = [pricing.price(V, p, codes, strike * V, 0.5, SEED) for p in (0.9, 0.7, 0.5, 0.3, 0.15, 0.05, 0.0)]
    lattice = [price.lattice_inr for price in prices]
    assert all(a < b for a, b in itertools.pairwise(lattice))
    # Monte Carlo reuses the same draws for every risk, so it can only rise too (it stays 0 while no path pays)
    assert all(a <= b for a, b in itertools.pairwise(price.monte_carlo_inr for price in prices))


def test_risk_and_cure_delay_lower_the_underlying():
    assert pricing.adjusted_spot(V, 0, 0) == V
    assert pricing.adjusted_spot(V, 0.5, 0) == pytest.approx(V * (1 - 0.5 * 0.6))  # half the risk × 60% loss
    assert pricing.adjusted_spot(V, 0, 1) == pytest.approx(V * math.exp(-0.07))  # a year's wait, at 7%
    assert pricing.longest_cure(["MUTATION_LAG", "BROKEN_LINK", "SHORT_HISTORY"]) == (12, "BROKEN_LINK")
    assert pricing.longest_cure(["SHORT_HISTORY"]) == (0, None)  # nothing to cure: an old chain cannot be made
    assert pricing.longest_cure([]) == (0, None)
    quick, slow = (pricing.price(V, 0.2, codes, V, 0.5, SEED) for codes in (["ACTIVE_CHARGE"], ["RESTRICTED_OVERLAP"]))
    assert (quick.cure_months, slow.cure_months) == (1, 18) and slow.lattice_inr < quick.lattice_inr


def test_the_static_dcf_is_blind_to_the_title_and_misprices_it_under_stress():
    assert pricing.static_dcf(V, 0.8 * V, 0.5) == pytest.approx(0.2 * V * math.exp(-0.035))
    assert pricing.static_dcf(V, V, 0.5) == 0  # at the money it says the right to wait is worth nothing
    clean = pricing.price(V, 0.02, [], 0.8 * V, 0.5, SEED)
    stressed = pricing.price(V, 0.6, ["BROKEN_LINK"], 0.8 * V, 0.5, SEED)
    assert clean.static_dcf_inr == stressed.static_dcf_inr  # the same number for a clean and a broken title
    assert clean.lattice_inr > clean.static_dcf_inr  # a clean title: owning the right now beats the discounted gain
    assert stressed.lattice_inr < 0.05 * stressed.static_dcf_inr  # under stress the DCF overvalues it 20 times over


def test_a_quote_prices_in_well_under_three_seconds():  # NFR-2: Monte Carlo ≤ 3 s
    started = time.perf_counter()
    pricing.price(V, 0.3, ["BROKEN_LINK"], V, 2.0, SEED)
    assert time.perf_counter() - started < 0.5


def test_a_basket_of_one_clean_parcel_prices_like_the_single_option():
    single, _ = pricing.mc_call(V, V, 0.5, SEED)
    basket, closes = pricing.basket_mc([V], [V], [0.0], [1.0], target_share=1.0, years=0.5, seed=SEED)
    assert basket == pytest.approx(single, rel=1e-9) and closes == 1


def test_a_basket_closes_only_when_the_target_share_clears():
    two = {"values": [V, V], "strikes": [V, V], "probabilities": [0.5, 0.5], "areas": [1.0, 1.0], "years": 0.5}
    both, both_close = pricing.basket_mc(**two, target_share=1.0, seed=SEED)
    either, either_closes = pricing.basket_mc(**two, target_share=0.5, seed=SEED)
    assert both_close == pytest.approx(0.25, abs=0.01)  # both titles must clear: ½ × ½
    assert either_closes == pytest.approx(0.75, abs=0.01)  # at least one of the two clears
    assert both < either
