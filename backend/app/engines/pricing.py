"""Prices the bayana as a call option on the parcel: risk and cure delay lower the underlying, a CRR lattice prices it,
antithetic Monte Carlo checks the lattice, and the static DCF is the baseline; plus the basket for assembly (FR-7, FR-9,
ARCHITECTURE §9). Pure: numbers in, numbers out, in floats (a premium is rounded once, when it is stored)."""

import math
from collections.abc import Iterable

import numpy as np

from app.schemas import Price

RATE = 0.07  # risk-free rate: about the 1-year G-sec yield
VOLATILITY = 0.15  # yearly volatility of land prices
LGD = 0.6  # loss given default: the share of the value lost if the title fails
# Lattice steps. 200 left deep out-of-the-money two-year options 1.4% below the closed form; 1,000 stay within 0.3%
STEPS = 1_000
# Monte Carlo paths, with antithetic draws and moment matching (draws below); 20,000 plain paths missed the 2% target on
# out-of-the-money options, where most risky parcels sit (§16). FR-7 asks for at least 3,000
PATHS = 200_000
TERM_DAYS = 182  # about six months: an option's life when a quote names no expiry, and the what-if's term (§9)

# Expected time to cure each flag, in months. Cures run in parallel, so the longest one sets the delay (§9).
# SHORT_HISTORY has none: an older chain cannot be made, only accepted.
CURE_MONTHS = {
    "RESTRICTED_OVERLAP": 18,
    "BROKEN_LINK": 12,
    "EXCLUDED_HEIR": 9,
    "CIRCULAR_FLIP": 6,
    "RAPID_FLIP": 6,
    "AREA_VARIANCE": 4,
    "MUTATION_LAG": 3,
    "ROR_MISMATCH": 3,
    "LIEN_MISMATCH": 2,
    "UNRELEASED_CHARGE": 2,
    "ACTIVE_CHARGE": 1,
}


def longest_cure(codes: Iterable[str]) -> tuple[int, str | None]:
    """The expected cure delay in months, and the flag that sets it (None when nothing needs curing)."""
    months, code = max(((CURE_MONTHS.get(code, 0), code) for code in codes), default=(0, None))
    return months, code if months else None


def adjusted_spot(value: float, probability: float, delay_years: float) -> float:
    """S₀ = V × (1 − p × LGD) × e^(−r × delay): the land's value less the expected loss from a failed title, received
    only once the cures are done."""
    return value * (1 - probability * LGD) * math.exp(-RATE * delay_years)


def crr_call(spot: float, strike: float, years: float, steps: int = STEPS) -> float:
    """Cox-Ross-Rubinstein binomial lattice. Each step the price goes up by u or down by 1/u, with the risk-neutral
    chance q that makes it grow at the risk-free rate on average; the payoffs at expiry are then discounted back.

    It prices exercise at expiry only. Land pays no dividend, so exercising a call early never pays (it gives up the
    interest on the strike): the right to buy *within* T is worth the same as buying *at* T."""
    dt = years / steps
    up = math.exp(VOLATILITY * math.sqrt(dt))
    q = (math.exp(RATE * dt) - 1 / up) / (up - 1 / up)
    ups = np.arange(steps + 1)  # node j at expiry went up j times and down steps − j times
    values = np.maximum(spot * up ** (2 * ups - steps) - strike, 0)
    for _ in range(steps):
        values = math.exp(-RATE * dt) * (q * values[1:] + (1 - q) * values[:-1])
    return float(values[0])


def mc_call(spot: float, strike: float, years: float, seed: int, paths: int = PATHS) -> tuple[float, float]:
    """Monte Carlo under the lattice's model: S_T = S₀ × e^((r − σ²/2)T + σ√T × Z). Returns the price and its standard
    error (from the antithetic pairs; approximate once the draws are rescaled)."""
    z = draws(np.random.default_rng(seed), paths)
    pairs = (payoff(spot, strike, years, z) + payoff(spot, strike, years, -z)) / 2  # one average per antithetic pair
    discount = math.exp(-RATE * years)
    return float(discount * pairs.mean()), float(discount * pairs.std(ddof=1) / math.sqrt(pairs.size))


def draws(rng: np.random.Generator, paths: int) -> np.ndarray:
    """Standard normal draws for half the paths; each is used as Z and as −Z (antithetic variates), so their mean is
    exactly 0. Rescaling them makes the variance exactly 1 too (moment matching): out-of-the-money payoffs depend on the
    spread of the draws, and a sample spread even 0.4% too wide moved prices by 2%."""
    z = rng.standard_normal(paths // 2)
    return z / np.sqrt(np.mean(z**2))


def payoff(spot: float, strike: float, years: float, z: np.ndarray) -> np.ndarray:
    return np.maximum(spot * growth(years, z) - strike, 0)


def growth(years: float, z: np.ndarray) -> np.ndarray:
    """Land-price growth to expiry for standard normal draws, under the risk-neutral model."""
    return np.exp((RATE - VOLATILITY**2 / 2) * years + VOLATILITY * math.sqrt(years) * z)


def static_dcf(value: float, strike: float, years: float) -> float:
    """The baseline (§16): today's value of buying at the strike, blind to risk, cure delay and the value of waiting."""
    return max(value - strike, 0) * math.exp(-RATE * years)


def price(value: float, probability: float, codes: Iterable[str], strike: float, years: float, seed: int) -> Price:
    """One parcel's bayana priced three ways: the lattice (the premium), Monte Carlo (its check) and the static DCF."""
    months, cause = longest_cure(codes)
    spot = adjusted_spot(value, probability, months / 12)
    monte_carlo, stderr = mc_call(spot, strike, years, seed)
    return Price(
        spot_inr=spot,
        cure_months=months,
        cure_flag=cause,
        lattice_inr=crr_call(spot, strike, years),
        monte_carlo_inr=monte_carlo,
        monte_carlo_stderr_inr=stderr,
        static_dcf_inr=static_dcf(value, strike, years),
        rate=RATE,
        volatility=VOLATILITY,
        lgd=LGD,
        steps=STEPS,
        paths=PATHS,
        seed=seed,
    )


def basket_mc(
    values: list[float],
    strikes: list[float],
    probabilities: list[float],
    areas: list[float],
    target_share: float,
    years: float,
    seed: int,
    paths: int = PATHS,
) -> tuple[float, float]:
    """An assembly of adjoining parcels as one option (FR-9). Each path draws one growth factor for the whole site (land
    nearby moves together) and, for each parcel, whether its title clears (chance 1 − p). The assembly closes only if
    the cleared parcels cover the target share of the area; the developer then buys them, at their value times the
    growth, for their strikes. Returns the price and the chance that the assembly closes."""
    rng = np.random.default_rng(seed)
    z = draws(rng, paths)
    site = growth(years, np.concatenate([z, -z]))  # the same draws as mc_call, so one clean parcel prices the same
    cleared = rng.random((site.size, len(values))) >= np.asarray(probabilities)  # a row per path, a column per parcel
    share = cleared @ np.asarray(areas, dtype=float) / sum(areas)
    closes = share >= target_share - 1e-9  # a tolerance for the rounding in the sums: 100% must mean 100%
    gain = (cleared @ np.asarray(values, dtype=float)) * site - cleared @ np.asarray(strikes, dtype=float)
    return float(math.exp(-RATE * years) * np.where(closes, np.maximum(gain, 0), 0).mean()), float(closes.mean())
