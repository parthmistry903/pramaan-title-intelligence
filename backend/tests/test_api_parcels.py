"""Parcels API: ingestion (422 naming the field, SHA-256 hash, idempotent replay, roles); the map's viewport, search
and zones; reading a parcel, its chain and its gaps (FR-1–FR-5)."""

import copy

import pytest
from sqlalchemy import func, select

from app.bundle import fingerprint
from app.data.seed import DEMO_PASSWORD
from app.db import SessionLocal
from app.models import Parcel
from app.schemas import BundleIn


def sign_in(client, role: str = "analyst"):
    client.post("/api/v1/auth/login", json={"email": f"{role}@pramaan.demo", "password": DEMO_PASSWORD})
    return client


def ingest(client, bundle: dict, key: str = "key-00000001"):
    return client.post("/api/v1/parcels/bundles", json=bundle, headers={"Idempotency-Key": key})


@pytest.fixture
def bundle(world) -> dict:
    """A clean bundle whose seller and buyer exist in the test world; flag-free under every rule."""
    seller, buyer = [party["id"] for party in world.parties if party["kind"] == "INDIVIDUAL"][:2]
    return {
        "parcel": {
            "ulpin": "27999000000001",
            "district": "Pune",
            "taluka": "Haveli",
            "village": "Lohegaon",
            "survey_no": "7",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[73.9, 18.6], [73.901, 18.6], [73.901, 18.601], [73.9, 18.601], [73.9, 18.6]]],
            },
            "recorded_area_sqm": 11_700,  # PostGIS measures about 11,700 m² for this square
            "value_inr": 5_000_000,
            "ror_holder_ids": [buyer],
            "cersai_checked": True,
        },
        "transfers": [
            {
                "registration_no": "HVL-1990-90001",
                "kind": "SALE",
                "deed_date": "1990-01-15",
                "executant_ids": [seller],
                "claimant_ids": [buyer],
                "consideration_inr": 100_000,
            }
        ],
        "mutations": [{"registration_no": "HVL-1990-90001", "status": "CERTIFIED", "entry_date": "1990-03-01"}],
    }


def test_ingest_stores_the_bundle_with_its_hash(client, bundle):
    response = ingest(sign_in(client), bundle)
    assert response.status_code == 201
    body = response.json()
    assert body["bundle_hash"] == fingerprint(BundleIn.model_validate(bundle))
    assert (body["flag_count"], body["worst_severity"]) == (0, None)
    parcel = client.get(f"/api/v1/parcels/{body['id']}").json()
    assert parcel["ulpin"] == "27999000000001" and parcel["bundle_hash"] == body["bundle_hash"]
    assert abs(parcel["polygon_area_sqm"] - 11_700) < 100
    assert [holder["id"] for holder in parcel["ror_holders"]] == bundle["parcel"]["ror_holder_ids"]


def test_ingest_refreshes_the_map_summary(client, bundle):
    bundle["parcel"] |= {"ulpin": "27999000000002", "ror_holder_ids": bundle["transfers"][0]["executant_ids"]}
    body = ingest(sign_in(client), bundle, key="key-00000002").json()
    assert (body["flag_count"], body["worst_severity"]) == (1, "MEDIUM")  # ROR_MISMATCH: the RoR shows the seller
    assert [flag["code"] for flag in client.get(f"/api/v1/parcels/{body['id']}/gaps").json()["flags"]] == [
        "ROR_MISMATCH"
    ]


def test_a_replayed_key_returns_the_first_response_and_adds_nothing(client, bundle):
    bundle["parcel"]["ulpin"] = "27999000000003"
    first = ingest(sign_in(client), bundle, key="key-00000003")
    again = ingest(client, bundle, key="key-00000003")
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json() == again.json()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).where(Parcel.ulpin == "27999000000003")) == 1


def test_a_reused_key_with_another_body_is_409(client, bundle):
    bundle["parcel"]["ulpin"] = "27999000000004"
    assert ingest(sign_in(client), bundle, key="key-00000004").status_code == 201
    bundle["parcel"]["survey_no"] = "8"
    assert ingest(client, bundle, key="key-00000004").status_code == 409


def test_a_known_ulpin_is_409(client, bundle):
    bundle["parcel"]["ulpin"] = "27999000000005"
    assert ingest(sign_in(client), bundle, key="key-00000005").status_code == 201
    response = ingest(client, bundle, key="key-00000006")
    assert response.status_code == 409 and response.json() == {"detail": "A parcel with this ULPIN already exists"}


def edit(path: tuple, value):
    """Set the value at `path` inside a copy of the bundle."""

    def apply(bundle: dict) -> dict:
        bundle = copy.deepcopy(bundle)
        target = bundle
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = value
        return bundle

    return apply


BOWTIE = {
    "type": "Polygon",
    "coordinates": [[[73.9, 18.6], [73.901, 18.601], [73.901, 18.6], [73.9, 18.601], [73.9, 18.6]]],
}
INVALID = {
    "ULPIN is not 14 digits": (edit(("parcel", "ulpin"), "27-999"), ["body", "parcel", "ulpin"]),
    "negative area": (edit(("parcel", "recorded_area_sqm"), -5), ["body", "parcel", "recorded_area_sqm"]),
    "unknown deed kind": (edit(("transfers", 0, "kind"), "LEASE"), ["body", "transfers", 0, "kind"]),
    "deed without claimants": (edit(("transfers", 0, "claimant_ids"), []), ["body", "transfers", 0, "claimant_ids"]),
    "ring that does not close": (
        edit(("parcel", "geometry", "coordinates"), [[[73.9, 18.6], [73.901, 18.6], [73.901, 18.601], [73.9, 18.601]]]),
        ["body", "parcel", "geometry", "coordinates"],
    ),
    "ring that crosses itself": (edit(("parcel", "geometry"), BOWTIE), ["body", "parcel", "geometry"]),
    "party that does not exist": (
        edit(("transfers", 0, "claimant_ids"), [999_999]),
        ["body", "transfers", 0, "claimant_ids"],
    ),
    "mutation of a deed not in the bundle": (
        edit(("mutations", 0, "registration_no"), "HVL-1990-99999"),
        ["body", "mutations", 0, "registration_no"],
    ),
}


@pytest.mark.parametrize("change, location", INVALID.values(), ids=INVALID.keys())
def test_an_invalid_bundle_gets_422_naming_the_field(client, bundle, change, location):
    response = ingest(sign_in(client), change(bundle), key="key-00000007")
    assert response.status_code == 422
    assert [error["loc"] for error in response.json()["detail"]] == [location]


def test_ingest_needs_an_idempotency_key(client, bundle):
    response = sign_in(client).post("/api/v1/parcels/bundles", json=bundle)
    assert response.status_code == 422 and response.json()["detail"][0]["loc"] == ["header", "idempotency-key"]


@pytest.mark.parametrize("role, status", [("buyer", 403), ("developer", 403)])
def test_only_analysts_and_admins_ingest(client, bundle, role, status):
    assert ingest(sign_in(client, role), bundle).status_code == status


@pytest.mark.parametrize("path", ["/1", "?bbox=0,0,1,1", "/search?q=12", "/zones"])
def test_reading_parcels_needs_a_session(client, path):
    assert client.get(f"/api/v1/parcels{path}").status_code == 401


def a_parcel() -> Parcel:
    """A seeded parcel whose survey number has a sub-division, like 12/3."""
    with SessionLocal() as db:
        return db.scalars(select(Parcel).where(Parcel.survey_no.contains("/")).order_by(Parcel.id).limit(1)).one()


def around(parcel_id: int, pad: float = 0.002) -> str:
    """A viewport bbox around a parcel's polygon, `pad` degrees wider on every side."""
    with SessionLocal() as db:
        g = Parcel.geom
        query = select(func.ST_XMin(g) - pad, func.ST_YMin(g) - pad, func.ST_XMax(g) + pad, func.ST_YMax(g) + pad)
        return ",".join(map(str, db.execute(query.where(Parcel.id == parcel_id)).one()))


def test_viewport_returns_the_polygons_in_the_box_and_their_centroids(client):
    parcel, signed_in = a_parcel(), sign_in(client, "buyer")
    response = signed_in.get(f"/api/v1/parcels?bbox={around(parcel.id)}")
    assert response.status_code == 200 and response.headers["content-type"] == "application/geo+json"
    polygons = response.json()["features"]
    assert parcel.id in [feature["id"] for feature in polygons]
    assert {feature["geometry"]["type"] for feature in polygons} == {"Polygon"}
    summary = {"ulpin", "village", "survey_no", "flag_count", "worst_severity", "risk_tier"}
    assert set(polygons[0]["properties"]) == summary
    points = signed_in.get(f"/api/v1/parcels?bbox={around(parcel.id)}&shape=point").json()["features"]
    assert sorted(point["id"] for point in points) == sorted(feature["id"] for feature in polygons)
    assert all(
        point["geometry"]["type"] == "Point" and point["properties"].keys() == {"risk_probability"} for point in points
    )


def test_a_viewport_with_no_parcels_is_an_empty_collection(client):
    response = sign_in(client).get("/api/v1/parcels?bbox=0,0,1,1")  # the Gulf of Guinea
    assert response.json() == {"type": "FeatureCollection", "features": []}


BAD_BOXES = {
    "three numbers": "73.7,18.5,73.8",
    "not numbers": "a,b,c,d",
    "west past east": "73.8,18.5,73.7,18.6",
    "longitude past 180": "73.7,18.5,190,18.6",
}


@pytest.mark.parametrize("bbox", BAD_BOXES.values(), ids=BAD_BOXES.keys())
def test_a_bad_bbox_is_422_naming_it(client, bbox):
    response = sign_in(client).get("/api/v1/parcels", params={"bbox": bbox})
    assert response.status_code == 422 and response.json()["detail"][0]["loc"] == ["query", "bbox"]


def test_search_finds_parcels_by_ulpin_survey_number_and_village(client):
    parcel, signed_in = a_parcel(), sign_in(client, "developer")

    def ids(q: str) -> list[int]:
        return [hit["id"] for hit in signed_in.get("/api/v1/parcels/search", params={"q": q}).json()]

    [hit] = signed_in.get("/api/v1/parcels/search", params={"q": parcel.ulpin}).json()
    assert hit["id"] == parcel.id and len(hit["center"]) == 2
    west, south, east, north = map(float, around(parcel.id, 0).split(","))
    assert west < hit["center"][0] < east and south < hit["center"][1] < north
    assert ids(parcel.ulpin[:-1]) == [parcel.id]  # a ULPIN prefix
    number = parcel.survey_no.split("/")[0]
    assert ids(f"{parcel.village.lower()} {number}") == [parcel.id]  # "12" finds 12/3; the village narrows it
    assert ids(f"{parcel.village[:4]} {parcel.survey_no}") == [parcel.id]  # part of a village name
    assert ids("Atlantis") == [] and ids("  ") == []


def test_zones_are_every_restricted_zone_as_geojson(client, world):
    zones = sign_in(client).get("/api/v1/parcels/zones").json()["features"]
    assert len(zones) == len(world.zones) and {zone["geometry"]["type"] for zone in zones} == {"Polygon"}
    assert {zone["properties"]["kind"] for zone in zones} <= {"FOREST", "WATER_BUFFER", "GOVT_LAND"}


def parcel_with(world, code: str) -> int:
    """The ID of a seeded parcel whose injected defects include `code`."""
    ulpin = next(ulpin for ulpin, injected in world.injected.items() if code in injected)
    with SessionLocal() as db:
        return db.scalar(select(Parcel.id).where(Parcel.ulpin == ulpin))


def test_chain_returns_owners_deeds_parties_and_flags(client, world):
    parcel_id = parcel_with(world, "BROKEN_LINK")
    chain = sign_in(client, "buyer").get(f"/api/v1/parcels/{parcel_id}/chain").json()
    assert len(chain["owners"]) == len(chain["deeds"]) + 1
    named = {party for owners in chain["owners"] for party in owners}
    assert named <= {int(party) for party in chain["parties"]}
    assert "BROKEN_LINK" in [flag["code"] for flag in chain["flags"]]
    broken = next(flag for flag in chain["flags"] if flag["code"] == "BROKEN_LINK")
    assert set(broken["evidence_ids"]) <= {deed["registration_no"] for deed in chain["deeds"]}


def test_gaps_return_values_evidence_and_completeness(client, world):
    parcel_id = parcel_with(world, "MUTATION_LAG")
    gaps = sign_in(client, "developer").get(f"/api/v1/parcels/{parcel_id}/gaps").json()
    lag = next(flag for flag in gaps["flags"] if flag["code"] == "MUTATION_LAG")
    assert lag["value"] > 12 and lag["evidence_ids"] and lag["severity"] in ("MEDIUM", "HIGH")
    assert 0.67 <= gaps["completeness"] <= 1


def test_an_unknown_parcel_is_404(client):
    signed_in = sign_in(client)
    assert [signed_in.get(f"/api/v1/parcels/999999{path}").status_code for path in ("", "/chain", "/gaps")] == [404] * 3
    assert signed_in.get("/api/v1/parcels/99999999999").status_code == 422  # past the ID column's range
