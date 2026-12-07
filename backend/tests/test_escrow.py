"""Escrow engine: only the lifecycle's moves are allowed, each moves the money in §9's table as balanced legs, and every
path ends with the escrow account at zero (FR-8)."""

import itertools
import uuid
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.engines import escrow

TODAY = date(2027, 1, 15)
STRIKE, PREMIUM = Decimal("20000000.00"), Decimal("150000.00")
TERMS = escrow.Terms(7, holder_id=3, seller_party_id=42, strike=STRIKE, premium=PREMIUM, expiry=date(2027, 6, 30))
WALLET, ESCROW, SELLER = "wallet:user:3", "escrow:option:7", "seller:party:42"


def every_path(state: str = "ISSUED"):
    """Each way through the lifecycle, from issue to an end state."""
    if not escrow.NEXT[state]:
        yield [state]
    for to in escrow.NEXT[state]:
        for rest in every_path(to):
            yield [state, *rest]


PATHS = list(every_path())
# What the holder's wallet and the seller end up with on each path (escrow always ends at zero)
OUTCOME = {
    "ISSUED→EXPIRED": (0, 0),
    "ISSUED→ESCROW_LOCKED→EXPIRED": (-PREMIUM, PREMIUM),  # the buyer walked away: the seller keeps the bayana
    "ISSUED→ESCROW_LOCKED→EXERCISED": (-STRIKE, STRIKE),  # the bayana counts toward the price
    "ISSUED→ESCROW_LOCKED→CURE_PENDING→EXERCISED": (-STRIKE, STRIKE),
    "ISSUED→ESCROW_LOCKED→CURE_PENDING→REFUNDED": (0, 0),  # the cure failed: the bayana comes back
}


def test_the_lifecycle_has_five_ways_to_end():
    assert sorted("→".join(path) for path in PATHS) == sorted(OUTCOME)


@pytest.mark.parametrize("path", PATHS, ids=["→".join(path) for path in PATHS])
def test_every_path_balances_and_ends_with_escrow_at_zero(path):
    balances, transactions = Counter(), []
    for state, to in itertools.pairwise(path):
        legs = escrow.legs(escrow.transition(state, to, TERMS, TODAY), uuid.uuid4(), TERMS.option_id)
        transactions.append(legs)
        for leg in legs:
            balances[leg["account"]] += leg["debit_inr"] - leg["credit_inr"]
    for legs in transactions:  # every transaction balances: debits = credits
        assert sum(leg["debit_inr"] for leg in legs) == sum(leg["credit_inr"] for leg in legs)
    assert balances[ESCROW] == 0
    assert (balances[WALLET], balances[SELLER]) == OUTCOME["→".join(path)]


def test_the_moves_follow_the_table():
    lock = escrow.transition("ISSUED", "ESCROW_LOCKED", TERMS, TODAY)
    assert [(m.debit, m.credit, m.amount) for m in lock] == [(ESCROW, WALLET, PREMIUM)]
    exercise = escrow.transition("ESCROW_LOCKED", "EXERCISED", TERMS, TODAY)
    assert [(m.debit, m.credit, m.amount) for m in exercise] == [
        (ESCROW, WALLET, STRIKE - PREMIUM),
        (SELLER, ESCROW, STRIKE),
    ]
    refund = escrow.transition("CURE_PENDING", "REFUNDED", TERMS, TODAY)
    assert [(m.debit, m.credit, m.amount) for m in refund] == [(WALLET, ESCROW, PREMIUM)]
    walk_away = escrow.transition("ESCROW_LOCKED", "EXPIRED", TERMS, TODAY)
    assert [(m.debit, m.credit, m.amount) for m in walk_away] == [(SELLER, ESCROW, PREMIUM)]
    assert escrow.transition("ISSUED", "EXPIRED", TERMS, TODAY) == []  # never funded: nothing to move
    assert escrow.transition("ESCROW_LOCKED", "CURE_PENDING", TERMS, TODAY) == []


def test_each_move_is_one_debit_leg_and_one_credit_leg():
    txn = uuid.uuid4()
    [debit, credit] = escrow.legs([escrow.Move(ESCROW, WALLET, PREMIUM, "Bayana")], txn, 7)
    assert debit == {"txn_id": txn, "option_id": 7, "memo": "Bayana", "account": ESCROW, "debit_inr": PREMIUM,
                     "credit_inr": 0}  # fmt: skip
    assert (credit["account"], credit["debit_inr"], credit["credit_inr"]) == (WALLET, 0, PREMIUM)


ILLEGAL = [(state, to) for state in escrow.NEXT for to in escrow.NEXT if to not in escrow.NEXT[state]]


@pytest.mark.parametrize("state, to", ILLEGAL, ids=[f"{state}→{to}" for state, to in ILLEGAL])
def test_an_illegal_transition_is_rejected(state, to):
    with pytest.raises(escrow.Illegal, match=f"cannot become {to}"):
        escrow.transition(state, to, TERMS, TODAY)


def test_an_option_is_exercised_on_or_before_its_expiry_date_only():
    expiry = TERMS.expiry
    assert "EXERCISED" in escrow.allowed("ESCROW_LOCKED", expiry, today=expiry)
    assert escrow.allowed("ESCROW_LOCKED", expiry, today=expiry + timedelta(days=1)) == ["CURE_PENDING", "EXPIRED"]
    assert escrow.allowed("CURE_PENDING", expiry, today=expiry + timedelta(days=1)) == ["REFUNDED"]
    with pytest.raises(escrow.Illegal, match="expired on 30 Jun 2027"):
        escrow.transition("ESCROW_LOCKED", "EXERCISED", TERMS, expiry + timedelta(days=1))
