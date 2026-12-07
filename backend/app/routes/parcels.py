"""Parcel records over HTTP: ingest a bundle; the map's viewport, search and zones; a parcel with its latest risk score,
its title chain and its gaps; queue a fresh score; the what-if cures and the evidence report (FR-1–FR-6, FR-10, FR-11,
§11)."""

import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy import ColumnElement, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import idempotency
from app.bundle import canonical, fingerprint, load_bundles, party_ids, polygon_ewkt, refresh_summaries, save_bundles
from app.config import ARTIFACTS_DIR, AS_OF
from app.db import redis_client
from app.engines import chain, gaps, risk, whatif
from app.models import Parcel, Party, RiskScore, Role, Transfer, User
from app.schemas import (
    Bundle,
    BundleIn,
    ChainOut,
    Gaps,
    Ingested,
    JobQueued,
    ParcelOut,
    Prediction,
    Report,
    Score,
    SearchHit,
    WhatIf,
    WhatIfIn,
)
from app.security import DB, current_user, require_roles
from app.worker import PARCEL_CACHE, score_parcel

router = APIRouter(prefix="/parcels", tags=["parcels"], dependencies=[Depends(current_user)])
AnalystOrAdmin = Annotated[User, Depends(require_roles(Role.ANALYST, Role.ADMIN))]
KeyHeader = Annotated[str, Header(min_length=8, max_length=200)]
ParcelId = Annotated[int, Path(ge=1, le=2**31 - 1)]  # the column's range: a bigger number is a 422, not a 500
NUMBER = r"-?\d+(\.\d+)?"
BBox = Annotated[str, Query(pattern=rf"^{NUMBER}(,{NUMBER}){{3}}$", description="minLon,minLat,maxLon,maxLat")]

# ponytail: a safety bound, twice the default seed, so the heatmap's one whole-map request is never cut. The map asks
# for polygons only when zoomed in, where a viewport holds at most two villages (~1,000 parcels at the default seed).
# Past this, a viewport shows only part of its parcels; vector tiles (NFR-15) are the upgrade.
ROW_LIMIT = 20_000
SEARCH_LIMIT = 8  # hits the search box lists; more words narrow them
ULPIN_PREFIX = 6  # shorter numbers are survey numbers: every ULPIN starts with 27 (Maharashtra), so "2" would match all
GEOJSON = "application/geo+json"  # the GeoJSON media type (RFC 7946)
REPORT_HASH = "X-Report-SHA256"  # the evidence report's hash travels beside it: a file cannot carry its own hash
# Every exported report carries these (§17), word for word as the footer of every screen (frontend app/layout.tsx)
DISCLAIMERS = [
    (
        "Not legal advice. Pramaan is an academic decision-support prototype, not a Title Search Report or legal opinion "
        "(Advocates Act 1961, ss. 29, 33). Any real transaction needs an enrolled advocate."
    ),
    (
        "Simulated finance. The options sandbox uses virtual funds. It offers no exchange-traded derivative (SCRA s. 18A), "
        "collective investment scheme or REIT unit. An ATS transfers no title (TPA s. 54)."
    ),
    (
        "Synthetic data. Ownership chains, mutations and liens are synthetic and pseudonymized. No portal was scraped, and "
        "no Aadhaar/PAN is stored (IT Act s. 43, DPDP Act 2023)."
    ),
    (
        "Presumptive records. Indian land records give presumptive, not guaranteed, title (Samiullah v. State of Bihar, "
        "2025). Map overlays are indicative and not valid for boundary measurement."
    ),
    (
        "AI uncertainty. Scores are probabilistic estimates trained on noisy labels. Parcels with thin evidence always go "
        "to human review, in line with RBI's FREE-AI principles."
    ),
]
# ponytail: a read that misses the cache while a new score commits can store the old score until this expires;
# delete the key again a moment after the commit if that ever shows
CACHE_SECONDS = 3600

# The database builds the GeoJSON (RFC 7946) itself, so Python passes the text through without parsing a polygon.
# ST_Intersects uses the GiST index on geom (NFR-1); parcels without a polygon never match. Coordinates keep 6
# decimals (about 11 cm). A heatmap point carries only what weighs it, its dispute probability: the whole map is 1.5 MB
# (130 KB gzipped).
VIEWPORT = text("""
    SELECT json_build_object('type', 'FeatureCollection', 'features', coalesce(json_agg(feature), '[]'))::text
    FROM (
        SELECT json_build_object(
            'type', 'Feature',
            'id', id,
            'geometry', ST_AsGeoJSON(CASE WHEN :points THEN ST_Centroid(geom) ELSE geom END, 6)::json,
            'properties', CASE
                WHEN :points THEN json_build_object('risk_probability', round(risk_probability::numeric, 3))
                ELSE json_build_object(
                    'ulpin', ulpin, 'village', village, 'survey_no', survey_no,
                    'flag_count', flag_count, 'worst_severity', worst_severity, 'risk_tier', risk_tier
                ) END
        ) AS feature
        FROM parcels
        WHERE ST_Intersects(geom, ST_MakeEnvelope(:west, :south, :east, :north, 4326))
        LIMIT :limit
    ) AS viewport
""")
ZONES = text("""
    SELECT json_build_object('type', 'FeatureCollection', 'features', coalesce(json_agg(json_build_object(
        'type', 'Feature', 'id', id, 'geometry', ST_AsGeoJSON(geom)::json,
        'properties', json_build_object('kind', kind, 'name', name)
    )), '[]'))::text
    FROM restricted_zones
""")


@router.post("/bundles", status_code=201)
def ingest_bundle(bundle: BundleIn, db: DB, user: AnalystOrAdmin, idempotency_key: KeyHeader) -> Ingested:
    """Store a parcel's records with their SHA-256 hash (FR-1), then queue its first risk score (FR-6). A replayed
    Idempotency-Key gets the first answer."""
    digest = fingerprint(bundle)
    if (first := idempotency.claim(db, idempotency_key, user.id, digest)) is not None:
        return Ingested.model_validate(first)
    check_references(db, bundle)
    try:
        [parcel_id] = save_bundles(db, [bundle])
    except IntegrityError:  # the unique ULPIN: every other reference was checked above
        raise HTTPException(409, "A parcel with this ULPIN already exists") from None
    refresh_summaries(db, [parcel_id])
    parcel = db.get(Parcel, parcel_id)
    result = Ingested(
        id=parcel_id,
        ulpin=parcel.ulpin,
        bundle_hash=digest,
        flag_count=parcel.flag_count,
        worst_severity=parcel.worst_severity,
    )
    idempotency.remember(db, idempotency_key, result.model_dump(mode="json"))
    db.commit()
    score_parcel.delay(parcel_id)
    return result


def check_references(db: Session, bundle: BundleIn) -> None:
    """The checks Pydantic cannot make alone: party IDs exist, mutations point at deeds in the bundle and the polygon
    is valid. Each failure names its field, exactly like a validation error (422, FR-1)."""
    known = set(db.scalars(select(Party.id).where(Party.id.in_(list(party_ids(bundle))))))
    errors = []

    def fail(location: tuple, message: str, value: object) -> None:
        errors.append({"type": "value_error", "loc": ("body", *location), "msg": message, "input": value})

    references = [(("parcel", "ror_holder_ids"), bundle.parcel.ror_holder_ids)]
    for i, deed in enumerate(bundle.transfers):
        references += [
            (("transfers", i, name), getattr(deed, name)) for name in ("executant_ids", "claimant_ids", "heir_ids")
        ]
    references += [(("charges", i, "lender_id"), [charge.lender_id]) for i, charge in enumerate(bundle.charges)]
    for location, ids in references:
        if unknown := sorted(set(ids) - known):
            fail(location, f"Unknown party ID {unknown}", ids)
    registration_nos = [deed.registration_no for deed in bundle.transfers]
    for i, registration_no in enumerate(registration_nos):
        if registration_no in registration_nos[:i]:
            fail(("transfers", i, "registration_no"), "Another deed in this bundle has this number", registration_no)
    for i, mutation in enumerate(bundle.mutations):
        if mutation.registration_no not in registration_nos:
            fail(
                ("mutations", i, "registration_no"), "No deed in this bundle has this number", mutation.registration_no
            )
    if polygon := bundle.parcel.geometry:
        is_valid = text("SELECT ST_IsValid(ST_GeomFromEWKT(:polygon))")
        if not db.scalar(is_valid, {"polygon": polygon_ewkt(polygon.coordinates)}):
            fail(("parcel", "geometry"), "The polygon is not valid: its boundary crosses itself", None)
    if errors:
        raise RequestValidationError(errors)


# The three routes below come before /{parcel_id}, or FastAPI would read "search" and "zones" as parcel IDs.


@router.get("", response_class=Response, responses={200: {"content": {GEOJSON: {}}}})
def viewport(bbox: BBox, db: DB, shape: Literal["polygon", "point"] = "polygon") -> Response:
    """GeoJSON of the parcels in the map's viewport (FR-5): their polygons, or their centroids for the heatmap.
    Each feature carries the map summary that colours it."""
    west, south, east, north = map(float, bbox.split(","))
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        message = "needs west < east within ±180 and south < north within ±90"
        raise RequestValidationError([{"type": "value_error", "loc": ("query", "bbox"), "msg": message, "input": bbox}])
    box = {"west": west, "south": south, "east": east, "north": north}
    return Response(db.scalar(VIEWPORT, box | {"points": shape == "point", "limit": ROW_LIMIT}), media_type=GEOJSON)


@router.get("/search")
def search(db: DB, q: Annotated[str, Query(min_length=1, max_length=60)]) -> list[SearchHit]:
    """Parcels that match every word of `q`: a ULPIN prefix, a survey number ("12" also finds 12/1 and 12/2) or part of
    a village name (FR-5). Each hit has its centre, so the map can fly to it."""
    if not (words := q.split()):
        return []

    def matches(word: str) -> ColumnElement[bool]:
        options = [
            Parcel.survey_no == word,
            Parcel.survey_no.startswith(f"{word}/", autoescape=True),
            Parcel.village.icontains(word, autoescape=True),
        ]
        if len(word) >= ULPIN_PREFIX:
            options.append(Parcel.ulpin.startswith(word, autoescape=True))
        return or_(*options)

    center = func.ST_Centroid(Parcel.geom)
    query = (
        select(Parcel.id, Parcel.ulpin, Parcel.village, Parcel.survey_no, Parcel.worst_severity, Parcel.risk_tier)
        .add_columns(func.ST_X(center), func.ST_Y(center))
        .where(*map(matches, words))
        .order_by(Parcel.ulpin)  # village by village, then in survey order
        .limit(SEARCH_LIMIT)
    )
    return [
        SearchHit(
            id=id_,
            ulpin=ulpin,
            village=village,
            survey_no=survey_no,
            worst_severity=severity,
            risk_tier=tier,
            center=None if lon is None else (lon, lat),
        )
        for id_, ulpin, village, survey_no, severity, tier, lon, lat in db.execute(query)
    ]


@router.get("/zones", response_class=Response, responses={200: {"content": {GEOJSON: {}}}})
def zones(db: DB) -> Response:
    """Every restricted zone (forest, water buffer, government land) as GeoJSON, for the map's zone layer (FR-4, FR-5)."""
    return Response(db.scalar(ZONES), media_type=GEOJSON)


def bundle_or_404(db: Session, parcel_id: int) -> Bundle:
    if (bundle := load_bundles(db, [parcel_id]).get(parcel_id)) is None:
        raise HTTPException(404, "No parcel with this ID")
    return bundle


def latest_score(db: Session, parcel_id: int) -> RiskScore | None:
    return db.scalar(select(RiskScore).where(RiskScore.parcel_id == parcel_id).order_by(RiskScore.id.desc()).limit(1))


@router.get("/{parcel_id}")
def get_parcel(parcel_id: ParcelId, db: DB) -> ParcelOut:
    """A parcel's summary (its RoR entry, polygon, holders and map summary) and its latest risk score. Cache-aside in
    Redis: a new score deletes the cached answer (FR-5, FR-6, NFR-1)."""
    if cached := redis_client.get(PARCEL_CACHE.format(parcel_id)):
        return ParcelOut.model_validate_json(cached)
    bundle = bundle_or_404(db, parcel_id)
    row = db.get(Parcel, parcel_id)
    latest = latest_score(db, parcel_id)
    parcel = ParcelOut(
        **dict(bundle.parcel),
        id=parcel_id,
        polygon_area_sqm=bundle.polygon_area_sqm,
        ror_holders=[bundle.parties[holder] for holder in bundle.parcel.ror_holder_ids],
        bundle_hash=row.bundle_hash,
        flag_count=row.flag_count,
        worst_severity=row.worst_severity,
        risk_tier=row.risk_tier,
        risk=Score.model_validate(latest) if latest else None,
    )
    redis_client.set(PARCEL_CACHE.format(parcel_id), parcel.model_dump_json(), ex=CACHE_SECONDS)
    return parcel


@router.post("/{parcel_id}/score", status_code=202)
def score(parcel_id: ParcelId, db: DB, user: AnalystOrAdmin) -> JobQueued:
    """Queue a fresh risk score on the worker (FR-6); poll GET /jobs/{job_id} for its result."""
    if db.get(Parcel, parcel_id) is None:
        raise HTTPException(404, "No parcel with this ID")
    return JobQueued(job_id=score_parcel.delay(parcel_id).id)


@router.get("/{parcel_id}/chain")
def get_chain(parcel_id: ParcelId, db: DB) -> ChainOut:
    """Owners in order, the deeds between them and the chain flags (FR-2, FR-3)."""
    bundle = bundle_or_404(db, parcel_id)
    return ChainOut(**dict(chain.build(bundle, AS_OF)), parties=bundle.parties, charges=bundle.charges)


@router.get("/{parcel_id}/gaps")
def get_gaps(parcel_id: ParcelId, db: DB) -> Gaps:
    """Record gaps with their values and evidence IDs, and the evidence completeness (FR-4)."""
    return gaps.check(bundle_or_404(db, parcel_id), AS_OF)


@router.post("/{parcel_id}/whatif")
def what_if(parcel_id: ParcelId, body: WhatIfIn, db: DB) -> WhatIf:
    """The parcel re-scored and re-priced as if the chosen cures were done (FR-10). Synchronous: the model and the
    lattice take milliseconds, so the panel follows each toggle. Nothing is saved."""
    bundle = bundle_or_404(db, parcel_id)
    return whatif.simulate(bundle, risk.load(ARTIFACTS_DIR / "model.json"), body.cures, AS_OF)


@router.get("/{parcel_id}/report", response_class=Response, responses={200: {"content": {"application/json": {}}}})
def report(parcel_id: ParcelId, db: DB) -> Response:
    """The evidence dossier as canonical JSON (FR-11): the records with their hashes, the flags, the latest score and the
    disclaimers, keys sorted and no spaces. Nothing in it depends on when it is asked for, so the same records and score
    always give the same bytes; their SHA-256 is in the X-Report-SHA256 header."""
    bundle = bundle_or_404(db, parcel_id)
    found = gaps.check(bundle, AS_OF)
    latest = latest_score(db, parcel_id)
    record = Report(
        **dict(bundle),
        records_as_of=AS_OF,
        bundle_hash=db.get(Parcel, parcel_id).bundle_hash,
        # As stored at ingestion: rehashing a deed read back from the database would differ (₹150000 comes back as
        # 150000.00), and the report must cite the hash the record arrived with
        deed_hashes=dict(
            db.execute(
                select(Transfer.registration_no, Transfer.source_hash).where(Transfer.parcel_id == parcel_id)
            ).all()
        ),
        flags=chain.build(bundle, AS_OF).flags + found.flags,
        completeness=found.completeness,
        missing=found.missing,
        # Without its timestamp: scoring the same records with the same model again changes nothing in the report
        score=Prediction.model_validate(latest) if latest else None,
        disclaimers=DISCLAIMERS,
    )
    body = canonical(record)
    return Response(
        body, media_type="application/json", headers={REPORT_HASH: hashlib.sha256(body.encode()).hexdigest()}
    )
