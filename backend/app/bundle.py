"""The only code that converts between bundles and database rows (ARCHITECTURE §5): save, load, map summary."""

import hashlib
import json
from collections import defaultdict

from geoalchemy2 import Geography
from pydantic import BaseModel
from sqlalchemy import Integer, any_, bindparam, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from app.config import AS_OF
from app.engines import chain, gaps
from app.models import Charge, Mutation, Parcel, Party, Transfer
from app.schemas import Bundle, BundleIn, ChargeIn, MutationIn, ParcelIn, PartyOut, Polygon, TransferIn, ZoneOverlap

SEVERITIES = ("HIGH", "MEDIUM", "LOW")  # worst first

# How much of each parcel lies in each restricted zone it touches. Neighbours that only share an edge measure 0%.
OVERLAPS = text("""
    SELECT p.id AS parcel_id, z.id AS zone_id, z.kind, z.name,
           100 * ST_Area(ST_Intersection(p.geom, z.geom)) / ST_Area(p.geom) AS percent
    FROM parcels p JOIN restricted_zones z ON ST_Intersects(p.geom, z.geom)
    WHERE p.id = ANY(:ids)
    ORDER BY z.id
""")


def canonical(record: BaseModel) -> str:
    """A record as canonical JSON: sorted keys and no spaces, so the same record is always the same text (FR-1, FR-11)."""
    return json.dumps(record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


def fingerprint(record: BaseModel) -> str:
    """SHA-256 of a record's canonical JSON: the same record always gets the same hash (FR-1)."""
    return hashlib.sha256(canonical(record).encode()).hexdigest()


def polygon_ewkt(coordinates: list[list[tuple[float, float]]]) -> str:
    """Polygon rings as PostGIS extended WKT in WGS 84."""
    rings = ",".join("(" + ",".join(f"{lon} {lat}" for lon, lat in ring) + ")" for ring in coordinates)
    return f"SRID=4326;POLYGON({rings})"


def party_ids(bundle: BundleIn) -> set[int]:
    """Every party a bundle's records name."""
    ids = set(bundle.parcel.ror_holder_ids) | {charge.lender_id for charge in bundle.charges}
    for deed in bundle.transfers:
        ids |= {*deed.executant_ids, *deed.claimant_ids, *deed.heir_ids}
    return ids


def save_bundles(db: Session, bundles: list[BundleIn]) -> list[int]:
    """Insert the bundles' rows (their parties must exist already) and return the new parcel IDs, in order.
    One statement per table, so the seed loads 10,000 parcels the same way ingestion stores one."""
    parcels = []
    for b in bundles:
        geom = polygon_ewkt(b.parcel.geometry.coordinates) if b.parcel.geometry else None
        parcels.append(b.parcel.model_dump(exclude={"geometry"}) | {"geom": geom, "bundle_hash": fingerprint(b)})
    parcel_ids = list(db.scalars(insert(Parcel).returning(Parcel.id, sort_by_parameter_order=True), parcels))

    deeds = [(parcel_id, deed) for parcel_id, b in zip(parcel_ids, bundles) for deed in b.transfers]
    transfer_id = {}  # (parcel ID, registration number) → transfer ID, so mutations can point at their deed
    if deeds:
        rows = [
            deed.model_dump() | {"parcel_id": parcel_id, "source_hash": fingerprint(deed)} for parcel_id, deed in deeds
        ]
        ids = db.scalars(insert(Transfer).returning(Transfer.id, sort_by_parameter_order=True), rows)
        transfer_id = {(parcel_id, deed.registration_no): id_ for (parcel_id, deed), id_ in zip(deeds, ids)}

    mutations, charges = [], []
    for parcel_id, b in zip(parcel_ids, bundles):
        for m in b.mutations:
            transfer = transfer_id[parcel_id, m.registration_no]
            mutations.append(
                {"parcel_id": parcel_id, "transfer_id": transfer, "status": m.status, "entry_date": m.entry_date}
            )
        charges += [charge.model_dump() | {"parcel_id": parcel_id} for charge in b.charges]
    if mutations:
        db.execute(insert(Mutation), mutations)
    if charges:
        db.execute(insert(Charge), charges)
    return parcel_ids


def load_bundles(db: Session, parcel_ids: list[int]) -> dict[int, Bundle]:
    """Rebuild bundles from the database, adding the parties' details and the two facts PostGIS measures.
    One query per table, however many parcels are asked for."""
    ids = bindparam("ids", parcel_ids, type_=ARRAY(Integer))  # one array parameter instead of one per ID
    area = func.ST_Area(Parcel.geom.cast(Geography))  # square metres on the WGS 84 spheroid
    transfers, mutations, charges, overlaps = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    # Rows in ID order (the order they were stored in), so the same records always make the same bundle: its hash,
    # its flags and the evidence report never depend on how the database happens to return them
    for deed in db.scalars(select(Transfer).where(Transfer.parcel_id == any_(ids)).order_by(Transfer.id)):
        transfers[deed.parcel_id].append(TransferIn.model_validate(deed))
    query = select(Mutation, Transfer.registration_no).join(Transfer).where(Mutation.parcel_id == any_(ids))
    for mutation, registration_no in db.execute(query.order_by(Mutation.id)):
        record = MutationIn(registration_no=registration_no, status=mutation.status, entry_date=mutation.entry_date)
        mutations[mutation.parcel_id].append(record)
    for charge in db.scalars(select(Charge).where(Charge.parcel_id == any_(ids)).order_by(Charge.id)):
        charges[charge.parcel_id].append(ChargeIn.model_validate(charge))
    for overlap in db.execute(OVERLAPS, {"ids": parcel_ids}).mappings():
        overlaps[overlap["parcel_id"]].append(ZoneOverlap.model_validate(dict(overlap)))

    bundles = {}
    for parcel, geojson, area_sqm in db.execute(
        select(Parcel, func.ST_AsGeoJSON(Parcel.geom), area).where(Parcel.id == any_(ids))
    ):
        record = ParcelIn.model_validate(parcel)
        record.geometry = Polygon.model_validate_json(geojson) if geojson else None
        bundles[parcel.id] = Bundle(
            parcel=record,
            transfers=transfers[parcel.id],
            mutations=mutations[parcel.id],
            charges=charges[parcel.id],
            parties={},  # filled below, with one query for all of them
            polygon_area_sqm=area_sqm,
            zone_overlaps=overlaps[parcel.id],
        )
    named = set().union(*map(party_ids, bundles.values()))
    query = select(Party).where(Party.id == any_(bindparam("named", list(named), type_=ARRAY(Integer))))
    details = {party.id: PartyOut.model_validate(party) for party in db.scalars(query)}
    for bundle in bundles.values():
        bundle.parties = {party_id: details[party_id] for party_id in party_ids(bundle)}
    return bundles


def refresh_summaries(db: Session, parcel_ids: list[int]) -> None:
    """Store each parcel's map summary (flag count, worst severity), derived from its chain and gap flags (§8)."""
    rows = []
    for parcel_id, bundle in load_bundles(db, parcel_ids).items():
        flags = chain.build(bundle, AS_OF).flags + gaps.check(bundle, AS_OF).flags
        worst = min((flag.severity for flag in flags), key=SEVERITIES.index, default=None)
        rows.append({"id": parcel_id, "flag_count": len(flags), "worst_severity": worst})
    if rows:
        db.execute(update(Parcel), rows)
