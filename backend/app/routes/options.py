"""Options over HTTP: queue a quote on the worker, issue an option from it, list a wallet's options, read one with its
ledger, and move it through escrow (FR-7, FR-8, NFR-4, NFR-5, §11)."""

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from celery.result import AsyncResult
from fastapi import APIRouter, Depends, Header, HTTPException, Path
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app import idempotency
from app.engines import escrow, pricing
from app.engines.risk import crore
from app.models import TRADERS, LedgerEntry, Option, Parcel, Role, User
from app.schemas import IssueIn, JobQueued, OptionDetail, Quote, QuoteIn, TransitionIn, Wallet
from app.security import DB, require_roles
from app.worker import celery_app, quote_option

router = APIRouter(prefix="/options", tags=["options"])
Trader = Annotated[User, Depends(require_roles(*TRADERS))]
KeyHeader = Annotated[str, Header(min_length=8, max_length=200)]
OptionId = Annotated[int, Path(ge=1, le=2**31 - 1)]

STRIKE_BAND = (Decimal("0.5"), Decimal(2))  # times the parcel's value: a price far from it is not a bayana deal
MIN_PREMIUM = Decimal("0.001")  # times the strike: a bayana under 0.1% of the price locks nothing real
TERM = timedelta(days=pricing.TERM_DAYS)  # about six months: an option's life when the request names no expiry (§9)
LONGEST_TERM = timedelta(days=730)


@router.post("/quote", status_code=202)
def quote(body: QuoteIn, db: DB, user: Trader) -> JobQueued:
    """Queue the pricing of a parcel's bayana on the worker (FR-7); poll GET /jobs/{job_id} for the quote."""
    parcel = db.get(Parcel, body.parcel_id)
    if parcel is None:
        raise HTTPException(404, "No parcel with this ID")
    if parcel.risk_tier is None:
        raise HTTPException(422, "This parcel has not been scored yet, so it cannot be priced")
    if parcel.risk_tier == "UNCLEAR":  # abstention means a person decides, so the model puts no number on it
        raise HTTPException(422, "This title's evidence is too thin to score, so it is not priced: ask an advocate")
    strike, expiry, today = body.strike_inr or parcel.value_inr, body.expiry_date or date.today() + TERM, date.today()
    errors = []
    if not STRIKE_BAND[0] * parcel.value_inr <= strike <= STRIKE_BAND[1] * parcel.value_inr:
        errors.append(field_error("strike_inr", "must be between half and twice the parcel's value", strike))
    if not today < expiry <= today + LONGEST_TERM:
        errors.append(field_error("expiry_date", "must be after today and at most two years away", expiry))
    if errors:
        raise RequestValidationError(errors)
    return JobQueued(job_id=quote_option.delay(user.id, parcel.id, str(strike), expiry.isoformat()).id)


def field_error(field: str, message: str, value: object) -> dict:
    """A validation error naming the body field, exactly like Pydantic's own (422)."""
    return {"type": "value_error", "loc": ("body", field), "msg": message, "input": value}


@router.post("", status_code=201)
def issue(body: IssueIn, db: DB, user: Trader, idempotency_key: KeyHeader) -> OptionDetail:
    """Issue an option from a finished quote (FR-8). The premium comes from the worker's quote, never from the client.
    A replayed Idempotency-Key gets the first answer and creates nothing (NFR-4)."""
    if (first := idempotency.claim(db, idempotency_key, user.id, request_hash("/options", body))) is not None:
        return OptionDetail.model_validate(first)
    # ponytail: a quote stays issuable until Celery drops its result (24 h), even if the parcel is re-scored meanwhile;
    # add a validity window (quoted_at) if prices must track every new score
    job = AsyncResult(body.quote_id, app=celery_app)
    try:
        quote = Quote.model_validate(job.result) if job.successful() else None
    except ValidationError:  # a finished job that is not a quote
        quote = None
    if quote is None or quote.holder_id != user.id:
        raise HTTPException(404, "No finished quote of yours with this ID: price the parcel again")
    premium = premium_for(quote)
    option = Option(
        kind="SINGLE",
        parcel_ids=[quote.parcel_id],
        holder_id=user.id,
        seller_party_id=quote.seller_party_id,
        strike_inr=quote.strike_inr,
        premium_inr=premium,
        expiry_date=quote.expiry_date,
        state="ISSUED",
        version=1,
        quote=quote.model_dump(mode="json"),
        history=[{"state": "ISSUED", "version": 1, "at": datetime.now(UTC).isoformat()}],
    )
    db.add(option)
    db.flush()  # gives the option its ID
    result = OptionDetail.model_validate(option)
    idempotency.remember(db, idempotency_key, result.model_dump(mode="json"))
    db.commit()
    return result


def premium_for(quote: Quote) -> Decimal:
    """The bayana an option issued from this quote costs: its lattice price to the paisa, if that is a real price at
    this strike (422 otherwise). The snapshot recorder (data/snapshot.py) asks the same question of every quote."""
    premium = round(Decimal(quote.lattice_inr), 2)
    if premium >= quote.strike_inr:  # the bayana counts toward the price, so it must be less than it
        raise HTTPException(
            422, f"At this strike the bayana (₹{premium:,}) would exceed the price: choose a higher one"
        )
    if premium < MIN_PREMIUM * quote.strike_inr:
        raise HTTPException(
            422, f"At this strike the option is worth almost nothing (₹{premium:,}): choose a lower one"
        )
    return premium


@router.get("")
def my_options(db: DB, user: Trader) -> Wallet:
    """The caller's virtual balance and their options, newest first (FR-8)."""
    options = db.scalars(select(Option).where(Option.holder_id == user.id).order_by(Option.id.desc()))
    return Wallet(balance_inr=balance(db, escrow.WALLET.format(user.id)), options=list(options))


@router.get("/{option_id}")
def get_option(option_id: OptionId, db: DB, user: Trader) -> OptionDetail:
    """One option with its ledger legs, for its holder or an admin (FR-8)."""
    option = db.get(Option, option_id)
    if option is None or (option.holder_id != user.id and user.role != Role.ADMIN):
        raise HTTPException(404, "No option of yours with this ID")
    return OptionDetail.model_validate(option)


@router.post("/{option_id}/transition")
def transition(
    option_id: OptionId, body: TransitionIn, db: DB, user: Trader, idempotency_key: KeyHeader
) -> OptionDetail:
    """Move an option through escrow in one database transaction (FR-8, NFR-4, NFR-5): claim the Idempotency-Key, lock
    the option's row, check the version and the funds, write the balanced legs, then raise the version."""
    path = f"/options/{option_id}/transition"
    if (first := idempotency.claim(db, idempotency_key, user.id, request_hash(path, body))) is not None:
        return OptionDetail.model_validate(first)
    # SELECT … FOR UPDATE: a concurrent transition of this option waits here, then reads the new version (a 409)
    option = db.get(Option, option_id, with_for_update=True)
    if option is None or option.holder_id != user.id:
        raise HTTPException(404, "No option of yours with this ID")
    if option.version != body.expected_version:
        raise HTTPException(
            409, f"This option changed since you read it: it is now {option.state}, version {option.version}"
        )
    terms = escrow.Terms(
        option.id, option.holder_id, option.seller_party_id, option.strike_inr, option.premium_inr, option.expiry_date
    )
    try:
        moves = escrow.transition(option.state, body.to, terms, date.today())
    except escrow.Illegal as refused:
        raise HTTPException(409, str(refused)) from None
    wallet = escrow.WALLET.format(user.id)
    # A balance is derived from the ledger, not stored, so lock the holder's row: two of their options (two requests)
    # then cannot spend the same rupees. FOR NO KEY UPDATE, not FOR UPDATE: inserting the Idempotency-Key row above
    # took a key-share lock on this row (its foreign key), and twin requests each holding one deadlocked FOR UPDATE
    db.get(User, user.id, with_for_update={"key_share": True})
    needed, available = sum(move.amount for move in moves if move.credit == wallet), balance(db, wallet)
    if needed > available:
        message = (
            f"Not enough virtual funds: this needs {crore(float(needed))}; your wallet holds {crore(float(available))}"
        )
        raise HTTPException(422, message)
    if moves:
        db.execute(insert(LedgerEntry), escrow.legs(moves, uuid.uuid4(), option.id))
    option.state, option.version = body.to, option.version + 1
    option.history = [
        *option.history,
        {"state": body.to, "version": option.version, "at": datetime.now(UTC).isoformat()},
    ]
    db.flush()
    result = OptionDetail.model_validate(option)
    idempotency.remember(db, idempotency_key, result.model_dump(mode="json"))
    db.commit()
    return result


def balance(db: Session, account: str) -> Decimal:
    """Debits − credits: what an account holds, summed from the ledger (§8)."""
    total = func.coalesce(func.sum(LedgerEntry.debit_inr - LedgerEntry.credit_inr), 0)
    return db.scalar(select(total).where(LedgerEntry.account == account))


def request_hash(path: str, body: BaseModel) -> str:
    """What a reused Idempotency-Key must match: the same path (so the same option) and the same body."""
    return hashlib.sha256(f"{path} {body.model_dump_json()}".encode()).hexdigest()
