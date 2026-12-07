"""Records the API's own answers for the static snapshot site (P9): `make snapshot` runs this beside the running stack and
writes frontend/public/snapshot/. Every number the snapshot shows is one of these answers, computed here by the real
engines, model and worker; the site only replays them. Nothing is written to the database."""

import itertools
import json
import logging
import os
import sys
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.config import AS_OF, SEED
from app.data.seed import DEMO_USERS, STARTING_BALANCE
from app.db import SessionLocal
from app.engines import escrow
from app.main import app
from app.models import User
from app.routes.options import premium_for
from app.schemas import Quote
from app.security import create_token, limit_writes

STRIKES = (80, 90, 100, 110)  # % of a parcel's value: the strikes each showcase parcel is priced at
TERMS = (91, 182, 365, 730)  # days to the last day to buy: three months up to the two-year limit
SHARES = range(50, 101, 5)  # % of a site's area that must clear: the assembly slider's steps
# SEED 42's row around the guided demo's parcel (Survey 35, Jejuri): survey 33 is UNCLEAR, so the site shows a holdout
# the model could not score, and every inner parcel splits the row
SITE = ("Jejuri", ("33", "34", "35", "36/1", "37"))
# The showcase: in every village, the parcel of each risk tier with the most flags (the richest dossier)
SHOWCASE = text("""
    SELECT DISTINCT ON (village, risk_tier) id FROM parcels
    WHERE risk_tier IS NOT NULL ORDER BY village, risk_tier, flag_count DESC, id
""")
SITE_IDS = text("SELECT id FROM parcels WHERE village = :village AND survey_no = ANY(:surveys) ORDER BY id")

logging.disable(logging.INFO)  # the request log of every recorded call would bury the summary line
client = TestClient(app)
app.dependency_overrides[limit_writes] = lambda: None  # thousands of recorded writes, none of which changes anything
with SessionLocal() as db:
    AS = {
        role.value: {"Authorization": f"Bearer {create_token(db.scalar(select(User).where(User.email == email)))}"}
        for email, _, role in DEMO_USERS
    }


def call(method: str, path: str, body: dict | None = None, role: str = "BUYER"):
    response = client.request(method, f"/api/v1{path}", json=body, headers=AS[role])
    response.raise_for_status()
    return response


def get(path: str, role: str = "BUYER") -> dict:
    return call("GET", path, role=role).json()


def post(path: str, body: dict, role: str = "BUYER") -> dict:
    return call("POST", path, body, role).json()


def jobs(path: str, bodies: list[dict], role: str) -> list[dict]:
    """Queue every job, then poll GET /jobs/{id} for each result: the worker prices them, as for any visitor."""
    ids = [post(path, body, role)["job_id"] for body in bodies]
    results = []
    for job_id in ids:
        while (job := get(f"/jobs/{job_id}"))["status"] not in ("SUCCESS", "FAILURE"):
            time.sleep(0.02)
        if job["status"] == "FAILURE":
            raise RuntimeError(f"{path} job {job_id} failed: {job['error']}")
        results.append(job["result"])
    return results


def dossier(parcel_id: int, expiries: list[str]) -> dict:
    """One parcel's dossier, its report's exact bytes, the what-if for every set of its cures and its quotes."""
    parcel = get(f"/parcels/{parcel_id}")
    report = call("GET", f"/parcels/{parcel_id}/report")
    record = {
        "parcel": parcel,
        "chain": get(f"/parcels/{parcel_id}/chain"),
        "gaps": get(f"/parcels/{parcel_id}/gaps"),
        "report": {"sha256": report.headers["X-Report-SHA256"], "body": report.text},
        "search": next(hit for hit in get(f"/parcels/search?q={parcel['ulpin']}") if hit["id"] == parcel_id),
    }
    cures = sorted(cure["name"] for cure in post(f"/parcels/{parcel_id}/whatif", {"cures": []})["available"])
    record["whatif"] = {
        ",".join(chosen): post(f"/parcels/{parcel_id}/whatif", {"cures": list(chosen)})
        for size in range(len(cures) + 1)
        for chosen in itertools.combinations(cures, size)
    }
    if parcel["risk_tier"] == "UNCLEAR":  # not priced: the API answers 422 and the page says why
        return record
    value = Decimal(parcel["value_inr"])
    terms = [(str(round(value * pct / 100)), expiry) for pct in STRIKES for expiry in expiries]
    bodies = [{"parcel_id": parcel_id, "strike_inr": strike, "expiry_date": expiry} for strike, expiry in terms]
    record["quotes"] = {
        f"{strike}|{expiry}": {"quote": quote, "issue": issue(quote)}
        for (strike, expiry), quote in zip(terms, jobs("/options/quote", bodies, "BUYER"), strict=True)
    }
    return record


def issue(quote: dict) -> dict:
    """What POST /options would answer about this quote: its premium, or the 422 that refuses it."""
    try:
        return {"premium_inr": str(premium_for(Quote.model_validate(quote)))}
    except HTTPException as refused:
        return {"detail": refused.detail}


def site(ids: list[int], expiries: list[str]) -> dict:
    """The assembly check of every selection of two or more of the site's parcels (so any "Take out" is recorded), and
    the basket quote of each one that can be priced, at every slider step and term."""
    checks, quotes = {}, {}
    for size in range(2, len(ids) + 1):
        for chosen in itertools.combinations(ids, size):
            checks[",".join(map(str, chosen))] = found = post("/assembly/check", {"parcel_ids": chosen}, "DEVELOPER")
            if not found["contiguous"] or any(p["risk_probability"] is None for p in found["parcels"]):
                continue
            asks = [(share, expiry) for share in SHARES for expiry in expiries]
            bodies = [{"parcel_ids": chosen, "target_share": share / 100, "expiry_date": e} for share, e in asks]
            for (share, expiry), quote in zip(asks, jobs("/assembly/quote", bodies, "DEVELOPER"), strict=True):
                quotes[f"{','.join(map(str, chosen))}|{share}|{expiry}"] = quote
    return {"checks": checks, "quotes": quotes}


def escrow_rules() -> dict:
    """The lifecycle and the money each move makes, read from escrow.transition itself: accounts and amounts are named
    by their role, so the site's in-browser ledger runs these rules and repeats none. The site's clock stays at the
    recording day, before every recorded expiry, so exercise is always allowed there (as escrow.allowed says)."""
    terms = escrow.Terms(1, 2, 3, strike=Decimal(1000), premium=Decimal(1), expiry=date.max)
    accounts = {escrow.ESCROW.format(1): "escrow", escrow.WALLET.format(2): "wallet", escrow.SELLER.format(3): "seller"}
    amounts = {Decimal(1): "premium", Decimal(999): "strike_less_premium", Decimal(1000): "strike"}
    return {
        state: {
            to: [
                {"debit": accounts[m.debit], "credit": accounts[m.credit], "amount": amounts[m.amount], "memo": m.memo}
                for m in escrow.transition(state, to, terms, AS_OF)
            ]
            for to in escrow.NEXT[state]
        }
        for state in escrow.NEXT
    }


def write(path: Path, data: dict | list | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, separators=(",", ":"), ensure_ascii=False))


def main(out: Path) -> None:
    started, today = time.perf_counter(), date.today()
    expiries = [(today + timedelta(days=days)).isoformat() for days in TERMS]
    for old in out.glob("**/*.json"):  # a parcel left out this time must not linger
        old.unlink()
    write(out / "admin/stats.json", get("/admin/stats", "ADMIN"))  # first, before this run's own requests fill it
    write(out / "admin/users.json", get("/admin/users", "ADMIN"))
    card = get("/model/card")
    write(out / "model-card.json", card)
    for shape in ("polygon", "point"):
        write(out / f"world/{shape}s.json", call("GET", f"/parcels?bbox=-180,-90,180,90&shape={shape}").text)
    write(out / "world/zones.json", call("GET", "/parcels/zones").text)

    village, surveys = SITE
    with SessionLocal() as db:
        showcase = list(db.scalars(SHOWCASE))
        site_ids = list(db.scalars(SITE_IDS, {"village": village, "surveys": list(surveys)}))
    if len(site_ids) != len(surveys):  # another SEED's world: no recorded site
        site_ids = []
    ids = sorted({*showcase, *site_ids})
    search = []
    for parcel_id in ids:
        record = dossier(parcel_id, expiries)
        search.append(record.pop("search"))
        write(out / f"parcels/{parcel_id}.json", record)
    write(out / "assembly.json", site(site_ids, expiries))
    write(
        out / "meta.json",
        {
            "model_version": card["model_version"],
            "seed": SEED,
            "records_as_of": AS_OF.isoformat(),
            "recorded_on": today.isoformat(),
            "commit": os.environ.get("COMMIT", "unknown"),
            "parcels": card["data"]["parcels"],
            "me": {role: get("/auth/me", role) for role in AS},
            "search": search,  # the showcase parcels as GET /parcels/search answers for each
            "site": site_ids,
            "strike_percents": STRIKES,
            "terms": [{"days": days, "expiry": expiry} for days, expiry in zip(TERMS, expiries, strict=True)],
            "starting_balance": str(STARTING_BALANCE),
            "accounts": {"wallet": escrow.WALLET, "escrow": escrow.ESCROW, "seller": escrow.SELLER},
            "escrow": escrow_rules(),
        },
    )
    print(f"snapshot: {len(ids)} parcels recorded in {time.perf_counter() - started:.0f} s → {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
