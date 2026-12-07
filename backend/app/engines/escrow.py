"""The option lifecycle and its double-entry ledger (FR-8, ARCHITECTURE §9). Pure: an option's state and terms in, the
money it moves out, as balanced ledger legs; routes/options.py locks the row, checks the version and writes them."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

# The lifecycle: each state and the states it may move to. Anything else is rejected (§9).
NEXT = {
    "ISSUED": ("ESCROW_LOCKED", "EXPIRED"),
    "ESCROW_LOCKED": ("CURE_PENDING", "EXERCISED", "EXPIRED"),
    "CURE_PENDING": ("EXERCISED", "REFUNDED"),
    "EXERCISED": (),
    "REFUNDED": (),
    "EXPIRED": (),
}

# Ledger accounts (§8). Balance = debits − credits, so money arriving in an account is a debit to it.
WALLET = "wallet:user:{}"
ESCROW = "escrow:option:{}"
SELLER = "seller:party:{}"
FAUCET = "platform:faucet"  # the source of each demo user's starting virtual balance


class Illegal(Exception):
    """A move the lifecycle does not allow (the API answers 409)."""


@dataclass(frozen=True)
class Terms:
    """What the ledger needs to know about an option."""

    option_id: int
    holder_id: int
    seller_party_id: int
    strike: Decimal
    premium: Decimal
    expiry: date


@dataclass(frozen=True)
class Move:
    """Money going from the `credit` account to the `debit` account. It becomes one debit leg and one credit leg of the
    same amount, so every move, and so every transaction, balances by construction."""

    debit: str
    credit: str
    amount: Decimal
    memo: str


def allowed(state: str, expiry: date, today: date) -> list[str]:
    """Where an option may go today: the lifecycle's next states, less exercise after the expiry date."""
    return [to for to in NEXT[state] if to != "EXERCISED" or today <= expiry]


def transition(state: str, to: str, terms: Terms, today: date) -> list[Move]:
    """The money that moves when an option goes from `state` to `to` (§9's table), or Illegal if it may not."""
    if to not in allowed(state, terms.expiry, today):
        if to in NEXT[state]:  # only exercise is ever refused for its date
            raise Illegal(f"The option expired on {terms.expiry:%d %b %Y}, so it can no longer be exercised")
        raise Illegal(f"An option that is {state} cannot become {to}")
    wallet = WALLET.format(terms.holder_id)
    escrow = ESCROW.format(terms.option_id)
    seller = SELLER.format(terms.seller_party_id)
    if to == "ESCROW_LOCKED":
        return [Move(escrow, wallet, terms.premium, "Bayana paid into escrow")]
    if to == "EXERCISED":  # the bayana counts toward the price, as in a real ATS
        return [
            Move(escrow, wallet, terms.strike - terms.premium, "Rest of the price paid into escrow"),
            Move(seller, escrow, terms.strike, "Escrow pays the seller the full price"),
        ]
    if to == "REFUNDED":
        return [Move(wallet, escrow, terms.premium, "Bayana refunded: the seller's cure failed")]
    if to == "EXPIRED" and state == "ESCROW_LOCKED":
        return [Move(seller, escrow, terms.premium, "Buyer walked away: the seller keeps the bayana")]
    return []  # starting a cure, or an unfunded option lapsing, moves no money


def legs(moves: list[Move], txn_id: UUID, option_id: int | None) -> list[dict]:
    """The ledger rows of one transaction: a debit leg and a credit leg per move."""
    rows = []
    for move in moves:
        shared = {"txn_id": txn_id, "option_id": option_id, "memo": move.memo}
        rows.append(shared | {"account": move.debit, "debit_inr": move.amount, "credit_inr": Decimal(0)})
        rows.append(shared | {"account": move.credit, "debit_inr": Decimal(0), "credit_inr": move.amount})
    return rows
