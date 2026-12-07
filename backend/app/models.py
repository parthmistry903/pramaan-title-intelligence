"""Database tables (ARCHITECTURE §8)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from geoalchemy2 import Geometry, WKBElement
from sqlalchemy import ARRAY, CheckConstraint, DateTime, Enum, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Role(StrEnum):
    """What a signed-in person may do (FR-12, ARCHITECTURE §3)."""

    ANALYST = "ANALYST"
    DEVELOPER = "DEVELOPER"
    BUYER = "BUYER"
    ADMIN = "ADMIN"


TRADERS = (Role.BUYER, Role.DEVELOPER, Role.ADMIN)  # the roles that may price, hold and settle options (§11)


# Allowed values of the record columns. Pydantic rejects anything else at the API (a 422), so they are text columns.
PartyKind = Literal["INDIVIDUAL", "COMPANY", "BANK"]
Gender = Literal["F", "M"]
TransferKind = Literal["SALE", "GIFT", "INHERITANCE", "PARTITION"]
MutationStatus = Literal["CERTIFIED", "PENDING", "REJECTED"]
ChargeSource = Literal["EC", "CERSAI"]
ZoneKind = Literal["FOREST", "WATER_BUFFER", "GOVT_LAND"]
Severity = Literal["HIGH", "MEDIUM", "LOW"]
RiskTier = Literal["LOW", "MEDIUM", "HIGH", "UNCLEAR"]  # UNCLEAR: too little evidence to score (§9)
OptionKind = Literal["SINGLE", "BASKET"]
OptionState = Literal["ISSUED", "ESCROW_LOCKED", "CURE_PENDING", "EXERCISED", "REFUNDED", "EXPIRED"]  # escrow.NEXT

MONEY = Numeric(14, 2)  # rupees (ARCHITECTURE §7)
PARTY_IDS = ARRAY(Integer)  # a deed's parties are always read with the deed, so no join table (§15)
POLYGON = Geometry("POLYGON", srid=4326)  # GeoAlchemy2 also creates a GiST index on every such column


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # always stored lower-case
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[Role] = mapped_column(Enum(Role, name="user_role"))
    password_hash: Mapped[str] = mapped_column(String(60))  # bcrypt output is always 60 characters
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Party(Base):
    """A person, company or bank named in the records. Synthetic (C-2): no Aadhaar or PAN field exists."""

    __tablename__ = "parties"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[PartyKind]
    gender: Mapped[Gender | None]  # individuals only; the heir rule needs it (§9)


class Parcel(Base):
    """One land parcel: its RoR (7/12) entry, its polygon and the map summary of its flags."""

    __tablename__ = "parcels"

    id: Mapped[int] = mapped_column(primary_key=True)
    ulpin: Mapped[str] = mapped_column(String(14), unique=True)
    district: Mapped[str] = mapped_column(String(60))
    taluka: Mapped[str] = mapped_column(String(60))
    village: Mapped[str] = mapped_column(String(60))
    survey_no: Mapped[str] = mapped_column(String(20))
    geom: Mapped[WKBElement | None] = mapped_column(POLYGON)
    recorded_area_sqm: Mapped[float]  # the area the RoR states
    value_inr: Mapped[Decimal] = mapped_column(MONEY)
    ror_holder_ids: Mapped[list[int]] = mapped_column(PARTY_IDS)
    cersai_checked: Mapped[bool]
    bundle_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 of the bundle as ingested (FR-1)
    # Map summary: derived from the engines' flags and refreshed whenever the records change (§8), and from the latest
    # risk score, refreshed by every new score (null until the parcel is first scored)
    flag_count: Mapped[int] = mapped_column(default=0)
    worst_severity: Mapped[Severity | None]
    risk_probability: Mapped[float | None]
    risk_tier: Mapped[RiskTier | None]


class Transfer(Base):
    """One ownership deed from the EC / Index-II: an edge of the title chain."""

    __tablename__ = "transfers"

    id: Mapped[int] = mapped_column(primary_key=True)
    parcel_id: Mapped[int] = mapped_column(ForeignKey("parcels.id"), index=True)
    kind: Mapped[TransferKind]
    deed_date: Mapped[date]
    registration_no: Mapped[str] = mapped_column(String(40))
    executant_ids: Mapped[list[int]] = mapped_column(PARTY_IDS)  # who signed the parcel away
    claimant_ids: Mapped[list[int]] = mapped_column(PARTY_IDS)  # who received it
    heir_ids: Mapped[list[int]] = mapped_column(PARTY_IDS)  # every legal heir (INHERITANCE and PARTITION only)
    consideration_inr: Mapped[Decimal | None] = mapped_column(MONEY)
    source_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 of the deed's record, cited as evidence


class Mutation(Base):
    """The revenue-record update (ferfar) that follows a deed."""

    __tablename__ = "mutations"

    id: Mapped[int] = mapped_column(primary_key=True)
    parcel_id: Mapped[int] = mapped_column(ForeignKey("parcels.id"), index=True)
    transfer_id: Mapped[int] = mapped_column(ForeignKey("transfers.id"))
    entry_date: Mapped[date | None]  # null while pending
    status: Mapped[MutationStatus]


class Charge(Base):
    """A loan secured on the parcel, as the EC or CERSAI records it."""

    __tablename__ = "charges"

    id: Mapped[int] = mapped_column(primary_key=True)
    parcel_id: Mapped[int] = mapped_column(ForeignKey("parcels.id"), index=True)
    lender_id: Mapped[int] = mapped_column(ForeignKey("parties.id"))
    source: Mapped[ChargeSource]
    amount_inr: Mapped[Decimal] = mapped_column(MONEY)
    created_on: Mapped[date]
    released_on: Mapped[date | None]  # null while the loan is active
    reference_no: Mapped[str] = mapped_column(String(40))


class RestrictedZone(Base):
    """Land no private title should cover: a forest, a water-body buffer or government land."""

    __tablename__ = "restricted_zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[ZoneKind]
    name: Mapped[str] = mapped_column(String(120))
    geom: Mapped[WKBElement] = mapped_column(POLYGON)


class Label(Base):
    """A parcel's simulated dispute outcome (§10). Training and evaluation only; never shown in the app."""

    __tablename__ = "labels"

    parcel_id: Mapped[int] = mapped_column(ForeignKey("parcels.id"), primary_key=True)
    disputed: Mapped[bool]  # the noisy training label; the true outcome on gold parcels
    is_gold: Mapped[bool]  # held out for the final metrics only


class RiskScore(Base):
    """One prediction of the risk model, logged with the model's version and a hash of its input (FR-6, NFR-6)."""

    __tablename__ = "risk_scores"

    id: Mapped[int] = mapped_column(primary_key=True)
    parcel_id: Mapped[int] = mapped_column(ForeignKey("parcels.id"), index=True)
    model_version: Mapped[str] = mapped_column(String(20))
    input_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 of the bundle the model read
    probability: Mapped[float | None]  # null when the model abstained
    tier: Mapped[RiskTier]
    abstained: Mapped[bool]
    reasons: Mapped[list[dict]] = mapped_column(JSONB)  # the five biggest SHAP contributions as sentences
    completeness: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Option(Base):
    """A bayana option: the right to buy parcels at the strike until the expiry date, priced from a quote (FR-7, FR-8).
    `version` goes up with every transition, so a request made from an older read is refused (NFR-5)."""

    __tablename__ = "options"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[OptionKind]
    parcel_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    holder_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    seller_party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"))  # who is paid: the parcel's current owner
    strike_inr: Mapped[Decimal] = mapped_column(MONEY)
    premium_inr: Mapped[Decimal] = mapped_column(MONEY)  # the bayana
    expiry_date: Mapped[date]  # the last day it may be exercised
    state: Mapped[OptionState]
    version: Mapped[int]
    quote: Mapped[dict] = mapped_column(JSONB)  # the price and everything it was computed from (schemas.Quote)
    history: Mapped[list[dict]] = mapped_column(JSONB)  # every state it has been in: state, version, when
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # Its ledger legs, oldest first. Read-only here: legs are only ever added as rows (escrow.legs)
    entries: Mapped[list["LedgerEntry"]] = relationship(order_by="LedgerEntry.id", viewonly=True)


class LedgerEntry(Base):
    """One leg of a double-entry transaction (FR-8). Each leg is a debit or a credit, never both; every `txn_id` sums to
    zero; a balance is debits − credits and is never stored (§8).

    ponytail: rows are only ever added by the code; revoke UPDATE and DELETE from the app's database role to make the
    ledger append-only in the database too."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("(debit_inr > 0 AND credit_inr = 0) OR (debit_inr = 0 AND credit_inr > 0)", name="one_side"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    txn_id: Mapped[uuid.UUID]  # the legs of one transaction share it
    option_id: Mapped[int | None] = mapped_column(ForeignKey("options.id"), index=True)  # None for faucet postings
    account: Mapped[str] = mapped_column(String(40), index=True)  # e.g. wallet:user:3 (escrow.py names them)
    debit_inr: Mapped[Decimal] = mapped_column(MONEY)
    credit_inr: Mapped[Decimal] = mapped_column(MONEY)
    memo: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IdempotencyKey(Base):
    """One row per Idempotency-Key: the primary key makes a replayed write impossible (NFR-4)."""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    request_hash: Mapped[str] = mapped_column(String(64))  # a reused key must come with the same body
    response: Mapped[dict | None] = mapped_column(JSONB)  # what the first request answered
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
