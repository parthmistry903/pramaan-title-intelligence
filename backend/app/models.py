"""Database tables (ARCHITECTURE §8)."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from geoalchemy2 import Geometry, WKBElement
from sqlalchemy import ARRAY, DateTime, Enum, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Role(StrEnum):
    """What a signed-in person may do (FR-12, ARCHITECTURE §3)."""

    ANALYST = "ANALYST"
    DEVELOPER = "DEVELOPER"
    BUYER = "BUYER"
    ADMIN = "ADMIN"


# Allowed values of the record columns. Pydantic rejects anything else at the API (a 422), so they are text columns.
PartyKind = Literal["INDIVIDUAL", "COMPANY", "BANK"]
Gender = Literal["F", "M"]
TransferKind = Literal["SALE", "GIFT", "INHERITANCE", "PARTITION"]
MutationStatus = Literal["CERTIFIED", "PENDING", "REJECTED"]
ChargeSource = Literal["EC", "CERSAI"]
ZoneKind = Literal["FOREST", "WATER_BUFFER", "GOVT_LAND"]
Severity = Literal["HIGH", "MEDIUM", "LOW"]
RiskTier = Literal["LOW", "MEDIUM", "HIGH", "UNCLEAR"]  # UNCLEAR: too little evidence to score (§9)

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


class IdempotencyKey(Base):
    """One row per Idempotency-Key: the primary key makes a replayed write impossible (NFR-4)."""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    request_hash: Mapped[str] = mapped_column(String(64))  # a reused key must come with the same body
    response: Mapped[dict | None] = mapped_column(JSONB)  # what the first request answered
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
