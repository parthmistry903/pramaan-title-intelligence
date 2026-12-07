"""Land assembly over HTTP: do the selected parcels form one site, which of them can hold it up, and what an option on
the whole site is worth (FR-9, §11). Developers and admins only."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.exceptions import RequestValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.engines import assembly
from app.models import Role, User
from app.routes.options import LONGEST_TERM, TERM, field_error
from app.schemas import Assembly, BasketIn, JobQueued, SiteIn, SiteParcel
from app.security import DB, require_roles
from app.worker import quote_basket

router = APIRouter(prefix="/assembly", tags=["assembly"])
Developer = Annotated[User, Depends(require_roles(Role.DEVELOPER, Role.ADMIN))]

SITE = text("""
    SELECT id, ulpin, village, survey_no, value_inr, risk_probability, risk_tier,
           ST_Area(geom::geography) AS area_sqm, ST_AsGeoJSON(geom, 6)::json AS geometry
    FROM parcels WHERE id = ANY(:ids) ORDER BY id
""")
# The pairs that share an edge. ST_Touches alone also pairs parcels that meet only at a corner, and no site can be built
# across a point, so the boundary they share must be a line (as ST_Union sees it: two corners make two pieces).
EDGES = text("""
    SELECT a.id, b.id FROM parcels a JOIN parcels b ON a.id < b.id
    WHERE a.id = ANY(:ids) AND b.id = ANY(:ids)
      AND ST_Touches(a.geom, b.geom) AND ST_Length(ST_Intersection(a.geom, b.geom)) > 0
""")


@router.post("/check")
def check(body: SiteIn, db: DB, user: Developer) -> Assembly:
    """Contiguity (one piece or several), the holdouts and the site's size (FR-9)."""
    rows = site(db, body.parcel_ids)
    edges = [(a, b) for a, b in db.execute(EDGES, {"ids": body.parcel_ids})]
    reasons = assembly.holdouts(body.parcel_ids, edges, {row.id: row.risk_tier for row in rows})
    found = assembly.pieces(body.parcel_ids, edges)
    return Assembly(
        contiguous=len(found) == 1,
        pieces=found,
        area_sqm=sum(row.area_sqm for row in rows),  # the parcels never overlap, so their areas add up to the union's
        value_inr=sum(row.value_inr for row in rows),
        parcels=[SiteParcel.model_validate(row._asdict() | {"holdout": reasons[row.id]}) for row in rows],
    )


@router.post("/quote", status_code=202)
def quote(body: BasketIn, db: DB, user: Developer) -> JobQueued:
    """Queue the pricing of an option on the whole site on the worker (FR-9); poll GET /jobs/{job_id} for the quote."""
    rows = site(db, body.parcel_ids)
    if unscored := [row for row in rows if row.risk_probability is None]:
        names = ", ".join(f"survey {row.survey_no} in {row.village}" for row in unscored)
        raise HTTPException(422, f"No risk score to price with for {names}: take them out, or ask an advocate")
    expiry, today = body.expiry_date or date.today() + TERM, date.today()
    if not today < expiry <= today + LONGEST_TERM:
        raise RequestValidationError(
            [field_error("expiry_date", "must be after today and at most two years away", expiry)]
        )
    return JobQueued(job_id=quote_basket.delay(body.parcel_ids, body.target_share, expiry.isoformat()).id)


def site(db: Session, parcel_ids: list[int]) -> list:
    """The selected parcels: 404 for an unknown one, 422 for one without a map polygon (it cannot touch anything)."""
    rows = db.execute(SITE, {"ids": parcel_ids}).all()
    if unknown := sorted(set(parcel_ids) - {row.id for row in rows}):
        raise HTTPException(404, f"No parcel with ID {unknown}")
    if shapeless := [row.id for row in rows if row.geometry is None]:
        message = f"Parcels {shapeless} have no map polygon, so they cannot join a site"
        raise RequestValidationError([field_error("parcel_ids", message, parcel_ids)])
    return rows
