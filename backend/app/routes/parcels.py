"""Parcel records over HTTP: ingest a bundle; read a parcel, its title chain and its gaps (FR-1–FR-4, §11)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path
from fastapi.exceptions import RequestValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import idempotency
from app.bundle import fingerprint, load_bundles, party_ids, polygon_ewkt, refresh_summaries, save_bundles
from app.config import AS_OF
from app.engines import chain, gaps
from app.models import Parcel, Party, Role, User
from app.schemas import Bundle, BundleIn, ChainOut, Gaps, Ingested, ParcelOut
from app.security import DB, current_user, require_roles

router = APIRouter(prefix="/parcels", tags=["parcels"], dependencies=[Depends(current_user)])
Ingester = Annotated[User, Depends(require_roles(Role.ANALYST, Role.ADMIN))]
KeyHeader = Annotated[str, Header(min_length=8, max_length=200)]
ParcelId = Annotated[int, Path(ge=1, le=2**31 - 1)]  # the column's range: a bigger number is a 422, not a 500


@router.post("/bundles", status_code=201)
def ingest_bundle(bundle: BundleIn, db: DB, user: Ingester, idempotency_key: KeyHeader) -> Ingested:
    """Store a parcel's records with their SHA-256 hash (FR-1). A replayed Idempotency-Key gets the first answer."""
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


def bundle_or_404(db: Session, parcel_id: int) -> Bundle:
    if (bundle := load_bundles(db, [parcel_id]).get(parcel_id)) is None:
        raise HTTPException(404, "No parcel with this ID")
    return bundle


@router.get("/{parcel_id}")
def get_parcel(parcel_id: ParcelId, db: DB) -> ParcelOut:
    """A parcel's summary: its RoR entry, polygon, holders and map summary."""
    bundle = bundle_or_404(db, parcel_id)
    row = db.get(Parcel, parcel_id)
    return ParcelOut(
        **dict(bundle.parcel),
        id=parcel_id,
        polygon_area_sqm=bundle.polygon_area_sqm,
        ror_holders=[bundle.parties[holder] for holder in bundle.parcel.ror_holder_ids],
        bundle_hash=row.bundle_hash,
        flag_count=row.flag_count,
        worst_severity=row.worst_severity,
    )


@router.get("/{parcel_id}/chain")
def get_chain(parcel_id: ParcelId, db: DB) -> ChainOut:
    """Owners in order, the deeds between them and the chain flags (FR-2, FR-3)."""
    bundle = bundle_or_404(db, parcel_id)
    return ChainOut(**dict(chain.build(bundle, AS_OF)), parties=bundle.parties, charges=bundle.charges)


@router.get("/{parcel_id}/gaps")
def get_gaps(parcel_id: ParcelId, db: DB) -> Gaps:
    """Record gaps with their values and evidence IDs, and the evidence completeness (FR-4)."""
    return gaps.check(bundle_or_404(db, parcel_id), AS_OF)
