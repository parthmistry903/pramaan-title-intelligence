"""Request and response shapes of the API (ARCHITECTURE §11), including the Bundle that every engine reads (§5)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, computed_field, field_validator

from app.engines import escrow
from app.models import (
    ChargeSource,
    Gender,
    MutationStatus,
    OptionKind,
    OptionState,
    PartyKind,
    RiskTier,
    Role,
    Severity,
    TransferKind,
    ZoneKind,
)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # lets it be built straight from a User row

    id: int
    email: str
    name: str
    role: Role


# ---- The bundle: every record of one parcel (FR-1) ----

Money = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]  # rupees, as the database stores them
Name = Annotated[str, Field(min_length=1, max_length=60)]
Lon = Annotated[float, Field(ge=-180, le=180)]
Lat = Annotated[float, Field(ge=-90, le=90)]


class Polygon(BaseModel):
    """A GeoJSON Polygon (RFC 7946): rings of [longitude, latitude] in WGS 84, the outer boundary first."""

    type: Literal["Polygon"]
    coordinates: list[Annotated[list[tuple[Lon, Lat]], Field(min_length=4)]] = Field(min_length=1)

    @field_validator("coordinates")
    @classmethod
    def rings_are_closed(cls, rings: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
        if any(ring[0] != ring[-1] for ring in rings):
            raise ValueError("every ring must end at its first position")
        return rings


class ParcelIn(BaseModel):
    """The parcel's RoR (7/12) entry and its map polygon."""

    model_config = ConfigDict(from_attributes=True)

    ulpin: str = Field(pattern=r"^\d{14}$")  # Unique Land Parcel ID (Bhu-Aadhaar)
    district: Name
    taluka: Name
    village: Name
    survey_no: str = Field(min_length=1, max_length=20)
    geometry: Polygon | None = None
    recorded_area_sqm: float = Field(gt=0, allow_inf_nan=False)
    value_inr: Money
    ror_holder_ids: list[int] = []  # empty when the RoR could not be read
    cersai_checked: bool = False  # was CERSAI searched for charges?


class TransferIn(BaseModel):
    """One ownership deed from the EC / Index-II."""

    model_config = ConfigDict(from_attributes=True)

    registration_no: str = Field(min_length=1, max_length=40)
    kind: TransferKind
    deed_date: date
    executant_ids: list[int] = Field(min_length=1)
    claimant_ids: list[int] = Field(min_length=1)
    heir_ids: list[int] = []
    consideration_inr: Money | None = None


class MutationIn(BaseModel):
    """The revenue-record update for a deed, matched to it by registration number."""

    registration_no: str = Field(min_length=1, max_length=40)
    status: MutationStatus
    entry_date: date | None = None


class ChargeIn(BaseModel):
    """A loan secured on the parcel, from the EC or CERSAI."""

    model_config = ConfigDict(from_attributes=True)

    reference_no: str = Field(min_length=1, max_length=40)
    lender_id: int
    source: ChargeSource
    amount_inr: Money
    created_on: date
    released_on: date | None = None


class BundleIn(BaseModel):
    """What POST /parcels/bundles accepts: the RoR and polygon, the deed chain, its mutations and the charges."""

    parcel: ParcelIn
    transfers: list[TransferIn] = []
    mutations: list[MutationIn] = []
    charges: list[ChargeIn] = []


class PartyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: PartyKind
    gender: Gender | None


class ZoneOverlap(BaseModel):
    """How much of the parcel lies in one restricted zone, as PostGIS measures it."""

    zone_id: int
    kind: ZoneKind
    name: str
    percent: float


class Bundle(BundleIn):
    """What every engine reads: the ingested records plus what the database adds. Clients cannot send these facts."""

    parties: dict[int, PartyOut]  # everyone the records name: names to show, gender for the heir rule
    polygon_area_sqm: float | None  # from the polygon, by PostGIS; None without a polygon
    zone_overlaps: list[ZoneOverlap]  # every restricted zone the polygon touches, by PostGIS


# ---- What the engines find (§9) ----

FlagCode = Literal[
    "BROKEN_LINK",
    "EXCLUDED_HEIR",
    "UNRELEASED_CHARGE",
    "CIRCULAR_FLIP",
    "RAPID_FLIP",
    "ACTIVE_CHARGE",
    "SHORT_HISTORY",
    "LIEN_MISMATCH",
    "RESTRICTED_OVERLAP",
    "MUTATION_LAG",
    "ROR_MISMATCH",
    "AREA_VARIANCE",
]


class Flag(BaseModel):
    """One problem an engine found, the measurement behind it and the records that prove it."""

    code: FlagCode
    severity: Severity
    value: float  # the measurement; `detail` names its unit
    detail: str  # one plain sentence
    evidence_ids: list[str]  # registration numbers, charge references, zone IDs, the ULPIN


class Chain(BaseModel):
    """The rebuilt title chain (FR-2, FR-3)."""

    owners: list[list[int]]  # who held the parcel before the first deed, then after each deed (party IDs)
    deeds: list[TransferIn]  # oldest first: deeds[i] takes the parcel from owners[i] to owners[i + 1]
    flags: list[Flag]


class Gaps(BaseModel):
    """Record gaps (FR-4) and how complete the evidence is."""

    flags: list[Flag]
    completeness: float  # share of the six evidence checks that pass; the risk model abstains below 0.67
    missing: list[str]  # the checks that failed


class Reason(BaseModel):
    """One TreeSHAP contribution, as a plain sentence with the records behind it (FR-6, §9)."""

    feature: str  # the model's column (features.FEATURES)
    contribution: float  # its change to the log-odds of a dispute: above 0 raises the risk, below 0 lowers it
    text: str
    evidence_ids: list[str]


class Risk(BaseModel):
    """What the risk engine says about one parcel (FR-6): a calibrated probability and its reasons, or UNCLEAR."""

    model_config = ConfigDict(from_attributes=True)

    probability: float | None  # chance of a dispute, 0-1; None when the model abstains
    tier: RiskTier
    abstained: bool
    reasons: list[Reason]  # the five biggest contributions, biggest first; none when abstaining
    completeness: float
    model_version: str


# ---- Responses ----


class Prediction(Risk):
    """A score with the hash of the records it read: what the evidence report cites (FR-11)."""

    input_hash: str


class Score(Prediction):
    """A logged prediction: a row of risk_scores (NFR-6)."""

    created_at: datetime


class JobQueued(BaseModel):
    job_id: str


class Job(BaseModel):
    """A background job (NFR-3): PENDING, STARTED, RETRY, SUCCESS or FAILURE. Celery cannot tell an unknown job from a
    queued one, so an unknown ID reads PENDING."""

    job_id: str
    status: str
    result: dict | None = None
    error: str | None = None


class Ingested(BaseModel):
    id: int
    ulpin: str
    bundle_hash: str
    flag_count: int
    worst_severity: Severity | None


class ParcelOut(ParcelIn):
    """A parcel's summary for the map panel and the dossier header."""

    id: int
    polygon_area_sqm: float | None
    ror_holders: list[PartyOut]
    bundle_hash: str
    flag_count: int
    worst_severity: Severity | None
    risk_tier: RiskTier | None  # None until the parcel is first scored
    risk: Score | None  # the latest score, with its reasons


class ChainOut(Chain):
    parties: dict[int, PartyOut]  # names for every party ID above
    charges: list[ChargeIn]  # loans, drawn as side markers on the chain graph


class SearchHit(BaseModel):
    """One parcel the map's search box found."""

    id: int
    ulpin: str
    village: str
    survey_no: str
    worst_severity: Severity | None
    risk_tier: RiskTier | None
    center: tuple[float, float] | None  # [longitude, latitude] to fly to; None when the parcel has no polygon


# ---- Options and escrow (FR-7, FR-8) ----


class Price(BaseModel):
    """What pricing.price() returns: one parcel's bayana priced three ways, with the model's settings (FR-7, §9).
    Rupees are floats here; the premium is rounded once, when an option stores it."""

    spot_inr: float  # S₀: the value less the expected loss from a failed title, discounted for the cure delay
    cure_months: int  # the longest expected cure among the parcel's flags
    cure_flag: FlagCode | None  # the flag that sets it
    lattice_inr: float  # CRR binomial lattice: the premium
    monte_carlo_inr: float  # antithetic Monte Carlo: the lattice's check
    monte_carlo_stderr_inr: float
    static_dcf_inr: float  # the baseline: blind to risk, cure delay and the value of waiting
    rate: float
    volatility: float
    lgd: float
    steps: int
    paths: int
    seed: int


class Quote(Price):
    """The quote_option job's result: a price with the parcel, score and terms it came from. POST /options issues an
    option from it, and the option keeps it as its audit trail."""

    holder_id: int  # who asked for it: only they may issue it
    parcel_id: int
    ulpin: str
    village: str
    survey_no: str
    seller_party_id: int  # the parcel's current owner, who is paid
    seller_name: str
    value_inr: Decimal
    risk_probability: float
    model_version: str
    strike_inr: Decimal
    expiry_date: date
    years: float  # time to expiry when quoted
    quoted_at: datetime


class QuoteIn(BaseModel):
    parcel_id: int = Field(ge=1, le=2**31 - 1)
    strike_inr: Money | None = None  # the agreed price; the parcel's value when left out
    expiry_date: date | None = None  # the last day to exercise; about six months away when left out


class IssueIn(BaseModel):
    quote_id: str = Field(min_length=1, max_length=64)  # the job ID that POST /options/quote returned


class TransitionIn(BaseModel):
    to: OptionState
    expected_version: int = Field(ge=1)  # the version the client last read: any other is a 409 (NFR-5)


class Step(BaseModel):
    """One state an option has been in."""

    state: OptionState
    version: int
    at: datetime


class Entry(BaseModel):
    """One ledger leg: a debit or a credit to one account."""

    model_config = ConfigDict(from_attributes=True)

    txn_id: UUID
    account: str
    debit_inr: Decimal
    credit_inr: Decimal
    memo: str
    created_at: datetime


class OptionOut(BaseModel):
    """An option as its holder sees it, with the moves they may make today."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: OptionKind
    parcel_ids: list[int]
    holder_id: int
    seller_party_id: int
    strike_inr: Decimal
    premium_inr: Decimal
    expiry_date: date
    state: OptionState
    version: int
    quote: Quote
    history: list[Step]
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def allowed(self) -> list[OptionState]:
        """The states it may move to today, from the lifecycle itself, so a client never offers an illegal move."""
        return escrow.allowed(self.state, self.expiry_date, date.today())


class OptionDetail(OptionOut):
    entries: list[Entry]  # its ledger legs, oldest first


class Wallet(BaseModel):
    """GET /options: the caller's virtual balance and their options, newest first."""

    balance_inr: Decimal
    options: list[OptionOut]


# ---- What-if, assembly, evidence report and admin (FR-9–FR-12, NFR-12) ----

CureName = Literal[
    "COMPLETE_MUTATION", "DISCHARGE_CERSAI_LIEN", "OBTAIN_RELEASE_DEED", "RECTIFY_ROR_AREA", "ADD_HEIR_CONSENT"
]


class WhatIfIn(BaseModel):
    cures: list[CureName] = Field(default=[], max_length=5)  # none: the parcel as its records stand


class Cure(BaseModel):
    """A document the seller could obtain, and the flags on this parcel it would resolve."""

    name: CureName
    label: str
    resolves: list[FlagCode]


class Outlook(BaseModel):
    """A parcel's risk and bayana, as its records stand or as if some cures were done (FR-10)."""

    probability: float | None  # None when the model abstains (UNCLEAR)
    tier: RiskTier
    cure_months: int  # the longest cure still ahead
    premium_inr: float | None  # the lattice price at a quote's default terms; None when UNCLEAR, which is not priced


class WhatIf(BaseModel):
    """POST /parcels/{id}/whatif: the cures that apply, the flags left after the chosen ones, and the outlook before and
    after them. Nothing is saved."""

    available: list[Cure]
    flags: list[Flag]
    before: Outlook
    after: Outlook


def distinct(ids: list[int]) -> list[int]:
    if len(set(ids)) != len(ids):
        raise ValueError("lists a parcel more than once")
    return ids


# A site: 2 to 20 parcels, each once. The basket's Monte Carlo keeps a draw per path and parcel (200,000 × 20 × 8 bytes
# = 32 MB on the worker)
ParcelIds = Annotated[
    list[Annotated[int, Field(ge=1, le=2**31 - 1)]], Field(min_length=2, max_length=20), AfterValidator(distinct)
]


class SiteIn(BaseModel):
    parcel_ids: ParcelIds


class BasketIn(SiteIn):
    target_share: float = Field(gt=0, le=1)  # the share of the site's area whose titles must clear for it to close
    expiry_date: date | None = None  # the last day to buy; about six months away when left out


HoldoutReason = Literal["SPLITS_SITE", "HIGH_RISK", "UNSCORED"]


class SiteParcel(BaseModel):
    """One parcel of a site, with why it could hold the assembly up (no reason: it is not a holdout)."""

    id: int
    ulpin: str
    village: str
    survey_no: str
    area_sqm: float  # of its polygon, by PostGIS
    value_inr: Decimal
    risk_probability: float | None
    risk_tier: RiskTier | None
    geometry: Polygon
    holdout: list[HoldoutReason]


class Assembly(BaseModel):
    """POST /assembly/check (FR-9): one contiguous site or not, its pieces, its holdouts and its size."""

    contiguous: bool
    pieces: list[list[int]]  # parcels joined through shared edges, largest piece first
    area_sqm: float
    value_inr: Decimal
    parcels: list[SiteParcel]


class BasketQuote(BaseModel):
    """The quote_basket job's result: an option on a whole site (FR-9)."""

    parcel_ids: list[int]
    target_share: float
    expiry_date: date
    years: float
    value_inr: float  # the site's value, which is also the strike: each parcel is bought at its value
    premium_inr: float
    close_probability: float  # the chance that the parcels whose titles clear cover the target share
    paths: int
    seed: int
    quoted_at: datetime


class Report(Bundle):
    """GET /parcels/{id}/report (FR-11): the parcel's records with their hashes, what the engines found, the latest score
    and the disclaimers. Built from stored records and the logged score only, so the same inputs give the same bytes."""

    records_as_of: date
    bundle_hash: str  # SHA-256 of the bundle as ingested
    deed_hashes: dict[str, str]  # registration number → SHA-256 of that deed's record
    flags: list[Flag]
    completeness: float
    missing: list[str]
    score: Prediction | None  # the latest logged score; None until the parcel is first scored
    disclaimers: list[str]


class Latency(BaseModel):
    samples: int  # the newest API responses kept in Redis
    p50_ms: float | None
    p95_ms: float | None


class DriftBin(BaseModel):
    upper: float | None  # the bin's upper edge; None for the last bin
    expected: float  # the share of the training parcels' scores in this bin
    actual: float  # the share of today's scores in it


class Drift(BaseModel):
    """Population stability index of the scores parcels carry today against the training parcels' scores."""

    psi: float
    scores: int
    bins: list[DriftBin]


class Failure(BaseModel):
    """A job that failed its last retry, from the dead-letter list (NFR-3)."""

    task: str
    error: str
    failed_at: datetime


class AdminStats(BaseModel):
    """GET /admin/stats (NFR-12)."""

    parcels: int
    tiers: dict[str, int]  # scored parcels per risk tier
    predictions: int  # rows in the prediction log
    options: int
    users: int
    model_version: str | None
    latency: Latency
    queue_depth: int  # jobs waiting for a worker
    dead_letters: int
    failures: list[Failure]  # the newest few
    drift: Drift | None  # None until a model trained since P6 has stored its reference scores
