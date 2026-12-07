"""The dossier's what-if and evidence report over HTTP: a cure lowers the score and moves the price within a second and
saves nothing; the report is canonical JSON that regenerates byte for byte, with its SHA-256 beside it, and cites every
record (FR-10, FR-11)."""

import hashlib
import json
import time

import pytest
from sqlalchemy import func, select

import app.routes.parcels
from app.db import SessionLocal
from app.models import Parcel, RiskScore, Transfer
from app.worker import score_parcels


def parcel_ids(tier: str | None = None) -> list[int]:
    """The test world's scored parcels with at least one flag (or of one tier), in ID order."""
    which = Parcel.risk_tier == tier if tier else (Parcel.risk_probability.is_not(None) & (Parcel.flag_count > 0))
    with SessionLocal() as db:
        return list(db.scalars(select(Parcel.id).where(which).order_by(Parcel.id)))


@pytest.fixture
def served_flag_model(flag_model, tmp_path, monkeypatch):
    """The API serves conftest's flag_model: the test world's own model learns no flag, so no cure could move it."""
    flag_model.booster.save_model(tmp_path / "model.json")
    monkeypatch.setattr(app.routes.parcels, "ARTIFACTS_DIR", tmp_path)


@pytest.mark.usefixtures("served_flag_model")
def test_a_cure_lowers_the_score_and_updates_the_price_within_a_second(client, bearer):  # FR-10's acceptance test
    buyer = bearer("buyer")
    for parcel_id in parcel_ids():  # the first parcel with a flag that a cure resolves and the model has learned
        path = f"/api/v1/parcels/{parcel_id}/whatif"
        offered = {cure["name"] for cure in client.post(path, json={}, headers=buyer).json()["available"]}
        if cures := sorted(offered & {"COMPLETE_MUTATION", "DISCHARGE_CERSAI_LIEN"}):
            break
    started = time.perf_counter()
    response = client.post(path, json={"cures": cures}, headers=buyer)
    elapsed = time.perf_counter() - started
    assert response.status_code == 200 and elapsed < 1, elapsed
    result = response.json()
    assert result["after"]["probability"] < result["before"]["probability"]
    assert result["after"]["premium_inr"] != result["before"]["premium_inr"]
    assert not {flag["code"] for flag in result["flags"]} & {"MUTATION_LAG", "ROR_MISMATCH", "LIEN_MISMATCH"}


def test_a_whatif_saves_nothing_and_every_role_may_ask(client, bearer):
    parcel_id = parcel_ids()[0]
    with SessionLocal() as db:
        logged = db.scalar(select(func.count()).select_from(RiskScore))
    for role in ("analyst", "developer", "buyer", "admin"):
        body = {"cures": ["COMPLETE_MUTATION", "OBTAIN_RELEASE_DEED"]}
        assert client.post(f"/api/v1/parcels/{parcel_id}/whatif", json=body, headers=bearer(role)).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(RiskScore)) == logged


def test_an_unclear_parcel_is_neither_scored_nor_priced_by_a_whatif(client, bearer):
    result = client.post(f"/api/v1/parcels/{parcel_ids('UNCLEAR')[0]}/whatif", json={}, headers=bearer("buyer")).json()
    assert result["before"] == result["after"]
    assert (result["before"]["tier"], result["before"]["premium_inr"]) == ("UNCLEAR", None)


def test_whatif_refuses_an_unknown_cure_and_an_unknown_parcel(client, bearer):
    buyer = bearer("buyer")
    response = client.post("/api/v1/parcels/1/whatif", json={"cures": ["PRAY"]}, headers=buyer)
    assert response.status_code == 422 and response.json()["detail"][0]["loc"][:2] == ["body", "cures"]
    assert client.post("/api/v1/parcels/99999999/whatif", json={}, headers=buyer).status_code == 404
    assert client.post("/api/v1/parcels/1/whatif", json={}).status_code == 401


def test_the_report_regenerates_identically_for_the_same_inputs(client, bearer):  # FR-11's acceptance test
    parcel_id = parcel_ids()[0]
    path = f"/api/v1/parcels/{parcel_id}/report"
    first = client.get(path, headers=bearer("analyst"))
    assert first.status_code == 200 and first.headers["content-type"] == "application/json"
    assert first.headers["x-report-sha256"] == hashlib.sha256(first.content).hexdigest()
    report = json.loads(first.content)
    assert first.text == json.dumps(report, sort_keys=True, separators=(",", ":"))  # canonical: sorted, no spaces
    score_parcels([parcel_id])  # a new prediction from the same records and model: the report must not change
    again = client.get(path, headers=bearer("buyer"))
    assert again.content == first.content and again.headers["x-report-sha256"] == first.headers["x-report-sha256"]


def test_the_report_cites_every_record_with_its_hash_and_the_score(client, bearer):
    parcel_id = parcel_ids()[0]
    report = client.get(f"/api/v1/parcels/{parcel_id}/report", headers=bearer("developer")).json()
    with SessionLocal() as db:
        stored = dict(
            db.execute(
                select(Transfer.registration_no, Transfer.source_hash).where(Transfer.parcel_id == parcel_id)
            ).all()
        )
        parcel = db.get(Parcel, parcel_id)
        latest = db.scalar(
            select(RiskScore).where(RiskScore.parcel_id == parcel_id).order_by(RiskScore.id.desc()).limit(1)
        )
    assert report["deed_hashes"] == stored  # each deed's hash is the one stored when it was ingested
    assert report["bundle_hash"] == parcel.bundle_hash and report["parcel"]["ulpin"] == parcel.ulpin
    assert len(report["flags"]) == parcel.flag_count and report["records_as_of"] == "2026-12-01"
    score = report["score"]
    assert (score["model_version"], score["input_hash"], score["tier"]) == (
        latest.model_version,
        latest.input_hash,
        latest.tier,
    )
    assert "created_at" not in score and len(report["disclaimers"]) == 5
    assert report["disclaimers"][0].startswith("Not legal advice.")
    assert client.get("/api/v1/parcels/99999999/report", headers=bearer("buyer")).status_code == 404
