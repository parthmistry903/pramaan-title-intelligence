"""Assembly over HTTP, on the test world's real polygons: three parcels in a row are one site whose middle parcel is a
holdout, removing it breaks the site, a corner is not a shared edge, a site is priced on the worker, and bad sites are
refused (FR-9). Roles are in test_api_roles.py."""

from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.db import SessionLocal

SHARE_AN_EDGE = "ST_Touches({a}.geom, {b}.geom) AND ST_Length(ST_Intersection({a}.geom, {b}.geom)) > 0"
ROW = text(f"""
    SELECT a.id, b.id, c.id FROM parcels b
    JOIN parcels a ON {SHARE_AN_EDGE.format(a="a", b="b")}
    JOIN parcels c ON {SHARE_AN_EDGE.format(a="c", b="b")}
    WHERE a.id < c.id AND NOT ST_Intersects(a.geom, c.geom)
      AND a.risk_probability IS NOT NULL AND b.risk_probability IS NOT NULL AND c.risk_probability IS NOT NULL
    ORDER BY b.id, a.id, c.id LIMIT 1
""")  # three scored parcels in a straight line: a | b | c, where a and c do not even meet
CORNER = text("""
    SELECT a.id, b.id FROM parcels a JOIN parcels b ON a.id < b.id AND ST_Touches(a.geom, b.geom)
    WHERE ST_Length(ST_Intersection(a.geom, b.geom)) = 0 ORDER BY a.id, b.id LIMIT 1
""")  # two parcels that meet at one point


def found(query) -> list[int]:
    with SessionLocal() as db:
        return list(db.execute(query).one())


def check(client, headers, ids):
    return client.post("/api/v1/assembly/check", json={"parcel_ids": ids}, headers=headers)


def test_three_parcels_in_a_row_are_one_site_and_the_middle_one_holds_it_together(client, bearer):
    a, b, c = found(ROW)
    response = check(client, bearer("developer"), [c, a, b])
    assert response.status_code == 200, response.text
    site = response.json()
    assert site["contiguous"] is True and site["pieces"] == [sorted([a, b, c])]
    by_id = {parcel["id"]: parcel for parcel in site["parcels"]}
    assert "SPLITS_SITE" in by_id[b]["holdout"] and "SPLITS_SITE" not in by_id[a]["holdout"] + by_id[c]["holdout"]
    assert site["area_sqm"] == pytest.approx(sum(parcel["area_sqm"] for parcel in site["parcels"]))
    assert all(parcel["geometry"]["type"] == "Polygon" for parcel in site["parcels"])


def test_removing_the_middle_parcel_flags_a_contiguity_break(client, bearer):  # FR-9's acceptance test
    a, _, c = found(ROW)
    site = check(client, bearer("developer"), [a, c]).json()
    assert site["contiguous"] is False and site["pieces"] == [[a], [c]]


def test_parcels_that_meet_only_at_a_corner_are_not_one_site(client, bearer):
    site = check(client, bearer("admin"), found(CORNER)).json()
    assert site["contiguous"] is False and len(site["pieces"]) == 2


@pytest.mark.usefixtures("eager")
def test_a_site_is_priced_on_the_worker_and_a_higher_target_closes_less_often(client, bearer):
    developer, ids = bearer("developer"), found(ROW)
    quotes = []
    for share in (0.3, 1.0):
        queued = client.post(
            "/api/v1/assembly/quote", json={"parcel_ids": ids, "target_share": share}, headers=developer
        )
        assert queued.status_code == 202, queued.text
        job = client.get(f"/api/v1/jobs/{queued.json()['job_id']}", headers=developer).json()
        assert job["status"] == "SUCCESS"
        quotes.append(job["result"])
    easy, all_of_it = quotes
    assert easy["parcel_ids"] == sorted(ids) and easy["paths"] == 200_000
    assert date.fromisoformat(easy["expiry_date"]) == date.today() + timedelta(days=182)
    assert 0 <= all_of_it["close_probability"] <= easy["close_probability"] <= 1
    assert 0 <= all_of_it["premium_inr"] <= easy["premium_inr"]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"parcel_ids": [1]}, "parcel_ids"),  # a site needs two parcels
        ({"parcel_ids": [1, 1]}, "parcel_ids"),
        ({"parcel_ids": list(range(1, 22))}, "parcel_ids"),  # more than 20
        ({"parcel_ids": [1, 2], "target_share": 0}, "target_share"),
        ({"parcel_ids": [1, 2], "target_share": 1.5}, "target_share"),
        ({"parcel_ids": [1, 2], "target_share": 0.8, "expiry_date": str(date.today())}, "expiry_date"),
    ],
)
def test_bad_sites_get_422_naming_the_field(client, bearer, body, field):
    path = "/api/v1/assembly/quote" if "target_share" in body else "/api/v1/assembly/check"
    response = client.post(path, json=body, headers=bearer("developer"))
    assert response.status_code == 422 and response.json()["detail"][0]["loc"][-1] == field


def test_unknown_and_unscored_parcels_are_refused(client, bearer):
    developer = bearer("developer")
    assert check(client, developer, [1, 99_999_999]).status_code == 404
    with SessionLocal() as db:
        unclear = db.scalar(text("SELECT id FROM parcels WHERE risk_tier = 'UNCLEAR' ORDER BY id LIMIT 1"))
    a, _, _ = found(ROW)
    body = {"parcel_ids": [a, unclear], "target_share": 0.5}
    response = client.post("/api/v1/assembly/quote", json=body, headers=developer)
    assert response.status_code == 422 and "No risk score to price with" in response.json()["detail"]
    assert (
        "UNSCORED" in {p["id"]: p for p in check(client, developer, [a, unclear]).json()["parcels"]}[unclear]["holdout"]
    )
