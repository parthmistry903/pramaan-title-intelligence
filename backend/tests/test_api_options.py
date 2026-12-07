"""Options over HTTP: a quote → issue → escrow deal run to the end with the ledger balanced at every step; idempotent
replays; twenty concurrent requests; stale versions; illegal moves; funds; privacy and roles; the faucet (FR-7, FR-8,
NFR-4, NFR-5). Each protection has a test that fails without it."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, insert, select

from app.data.seed import STARTING_BALANCE, seed_wallets
from app.db import SessionLocal
from app.engines import escrow
from app.models import TRADERS, IdempotencyKey, LedgerEntry, Option, Parcel, Role, User
from app.security import create_token, hash_password
from app.worker import celery_app

pytestmark = pytest.mark.usefixtures("eager")  # quotes run on an in-process worker; their results stay in Redis


def demo(role: str) -> dict:
    """Headers that sign in as a demo user (a Bearer token: no login, so no rate limit)."""
    with SessionLocal() as db:
        return headers_for(db.scalar(select(User).where(User.email == f"{role}@pramaan.demo")))


def headers_for(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user)}"}


def new_buyer(funds: Decimal = Decimal(0)) -> tuple[User, dict]:
    """A buyer of our own with exactly `funds` in their wallet, so other tests cannot change their balance."""
    with SessionLocal.begin() as db:
        user = User(email=f"{uuid.uuid4().hex[:12]}@test.demo", name="Test Buyer", role=Role.BUYER)
        user.password_hash = hash_password("unused-password")
        db.add(user)
        db.flush()
        if funds:
            move = escrow.Move(escrow.WALLET.format(user.id), escrow.FAUCET, funds, "Test funds")
            db.execute(insert(LedgerEntry), escrow.legs([move], uuid.uuid4(), None))
    return user, headers_for(user)


def parcel(tier: str | None = None) -> Parcel:
    """A parcel of the tier, or else the safest scored one: at a strike of its value its bayana is worth a few
    percent of it."""
    scored = Parcel.risk_tier == tier if tier else Parcel.risk_probability.is_not(None)
    with SessionLocal() as db:
        return db.scalar(select(Parcel).where(scored).order_by(Parcel.risk_probability, Parcel.id).limit(1))


def quote(client, headers: dict, parcel_id: int, **terms) -> str:
    """Price a parcel and return the finished quote's ID."""
    queued = client.post("/api/v1/options/quote", json={"parcel_id": parcel_id, **terms}, headers=headers)
    assert queued.status_code == 202, queued.text
    return queued.json()["job_id"]


def issue(client, headers: dict, quote_id: str, key: str | None = None):
    key = key or uuid.uuid4().hex
    return client.post("/api/v1/options", json={"quote_id": quote_id}, headers=headers | {"Idempotency-Key": key})


def new_option(client, headers: dict, **terms) -> dict:
    response = issue(client, headers, quote(client, headers, parcel().id, **terms))
    assert response.status_code == 201, response.text
    return response.json()


def move(client, headers: dict, option: dict, to: str, key: str | None = None, version: int | None = None):
    body = {"to": to, "expected_version": version or option["version"]}
    key = key or uuid.uuid4().hex
    return client.post(
        f"/api/v1/options/{option['id']}/transition", json=body, headers=headers | {"Idempotency-Key": key}
    )


def in_days(days: int) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def balance(account: str) -> Decimal:
    with SessionLocal() as db:
        total = func.coalesce(func.sum(LedgerEntry.debit_inr - LedgerEntry.credit_inr), 0)
        return db.scalar(select(total).where(LedgerEntry.account == account))


def legs_of(option_id: int) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(LedgerEntry).where(LedgerEntry.option_id == option_id))


def test_a_deal_runs_from_quote_to_exercise_and_escrow_ends_at_zero(client):
    buyer = demo("buyer")
    land = parcel()
    job = client.get(f"/api/v1/jobs/{quote(client, buyer, land.id)}", headers=buyer).json()
    priced = job["result"]
    assert job["status"] == "SUCCESS" and priced["parcel_id"] == land.id
    assert Decimal(priced["strike_inr"]) == land.value_inr  # the strike defaults to the value
    assert date.fromisoformat(priced["expiry_date"]) == date.today() + timedelta(days=182)  # about six months
    assert abs(priced["monte_carlo_inr"] - priced["lattice_inr"]) <= 0.02 * priced["lattice_inr"]  # FR-7
    wallet = escrow.WALLET.format(client.get("/api/v1/auth/me", headers=buyer).json()["id"])
    before = balance(wallet)

    option = issue(client, buyer, job["job_id"]).json()
    premium, strike = Decimal(option["premium_inr"]), Decimal(option["strike_inr"])
    assert (option["state"], option["version"], option["allowed"]) == ("ISSUED", 1, ["ESCROW_LOCKED", "EXPIRED"])
    assert premium == round(Decimal(priced["lattice_inr"]), 2) and option["entries"] == []

    option = move(client, buyer, option, "ESCROW_LOCKED").json()
    assert (option["state"], option["version"], len(option["entries"])) == ("ESCROW_LOCKED", 2, 2)
    assert balance(wallet) == before - premium and balance(escrow.ESCROW.format(option["id"])) == premium

    option = move(client, buyer, option, "EXERCISED").json()
    assert (option["state"], option["version"], option["allowed"], len(option["entries"])) == ("EXERCISED", 3, [], 6)
    assert balance(wallet) == before - strike  # the bayana counted toward the price
    assert balance(escrow.ESCROW.format(option["id"])) == 0
    assert balance(escrow.SELLER.format(option["seller_party_id"])) >= strike
    assert [step["state"] for step in option["history"]] == ["ISSUED", "ESCROW_LOCKED", "EXERCISED"]
    assert client.get(f"/api/v1/options/{option['id']}", headers=buyer).json() == option


def test_a_replayed_key_returns_the_first_response_and_adds_no_rows(client):
    buyer = demo("developer")
    quote_id, held = (
        quote(client, buyer, parcel().id),
        len(client.get("/api/v1/options", headers=buyer).json()["options"]),
    )
    first, again = (
        issue(client, buyer, quote_id, key="issue-key-0001"),
        issue(client, buyer, quote_id, "issue-key-0001"),
    )
    assert (first.status_code, again.status_code) == (201, 201) and first.json() == again.json()
    assert len(client.get("/api/v1/options", headers=buyer).json()["options"]) == held + 1

    option = first.json()
    locked = move(client, buyer, option, "ESCROW_LOCKED", key="lock-key-0001")
    replay = move(client, buyer, option, "ESCROW_LOCKED", key="lock-key-0001")  # expected_version 1 again: a retry
    assert (locked.status_code, replay.status_code) == (200, 200) and locked.json() == replay.json()
    assert legs_of(option["id"]) == 2
    other_body = move(client, buyer, option, "EXPIRED", key="lock-key-0001")
    assert other_body.status_code == 409 and "different request" in other_body.json()["detail"]


def test_twenty_concurrent_identical_requests_write_one_set_of_entries(client):
    """NFR-4: the idempotency key's primary key lets one request through; the other 19 wait, then get its answer."""
    buyer = demo("buyer")
    option = new_option(client, buyer)
    responses = at_once(20, lambda _: move(client, buyer, option, "ESCROW_LOCKED", key="same-key-for-all-twenty"))
    assert [r.status_code for r in responses] == [200] * 20
    assert len({r.text for r in responses}) == 1  # everyone got the same answer
    assert legs_of(option["id"]) == 2  # one debit and one credit: one set of entries
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).where(IdempotencyKey.key == "same-key-for-all-twenty")) == 1


def test_twenty_concurrent_transitions_of_one_option_write_once(client):
    """NFR-5: SELECT … FOR UPDATE queues them on the row; after the first, the rest read version 2 and get 409."""
    buyer = demo("buyer")
    option = new_option(client, buyer)
    responses = at_once(20, lambda _: move(client, buyer, option, "ESCROW_LOCKED"))  # 20 different keys
    assert sorted(r.status_code for r in responses) == [200] + [409] * 19
    assert legs_of(option["id"]) == 2


def test_a_wallet_cannot_be_spent_twice_by_concurrent_requests(client):
    """The holder's row lock: ten options locking at once from a wallet that holds three bayanas pay three."""
    _, probe = new_buyer()
    premium = Decimal(new_option(client, probe)["premium_inr"])
    user, buyer = new_buyer(funds=3 * premium)
    options = [new_option(client, buyer) for _ in range(10)]
    assert {Decimal(option["premium_inr"]) for option in options} == {premium}  # same parcel, terms and seed
    responses = at_once(10, lambda i: move(client, buyer, options[i], "ESCROW_LOCKED"))
    assert sorted(r.status_code for r in responses) == [200] * 3 + [422] * 7
    assert balance(escrow.WALLET.format(user.id)) == 0


def test_a_stale_version_is_409_and_changes_nothing(client):
    buyer = demo("buyer")
    option = new_option(client, buyer)
    assert move(client, buyer, option, "ESCROW_LOCKED").status_code == 200
    stale = move(client, buyer, option, "EXERCISED", version=1)  # read before the lock
    assert stale.status_code == 409 and "changed since you read it" in stale.json()["detail"]
    assert legs_of(option["id"]) == 2


def test_an_illegal_transition_is_409(client):
    buyer = demo("buyer")
    option = new_option(client, buyer)
    refused = move(client, buyer, option, "EXERCISED")  # it must be paid for in escrow first
    assert refused.status_code == 409 and refused.json()["detail"] == "An option that is ISSUED cannot become EXERCISED"
    assert move(client, buyer, option, "EXPIRED").json()["allowed"] == []  # an unfunded option lapses; nothing after
    assert legs_of(option["id"]) == 0


def test_insufficient_funds_is_422_and_changes_nothing(client):
    _, buyer = new_buyer()  # an empty wallet
    option = new_option(client, buyer)
    refused = move(client, buyer, option, "ESCROW_LOCKED")
    assert refused.status_code == 422 and refused.json()["detail"].startswith("Not enough virtual funds")
    assert legs_of(option["id"]) == 0
    assert client.get(f"/api/v1/options/{option['id']}", headers=buyer).json()["version"] == 1


def test_a_deal_can_end_in_a_refund_or_a_walk_away(client):
    buyer = demo("admin")
    refunded = move(client, buyer, new_option(client, buyer), "ESCROW_LOCKED").json()
    refunded = move(client, buyer, refunded, "CURE_PENDING").json()
    refunded = move(client, buyer, refunded, "REFUNDED").json()
    walked = move(client, buyer, new_option(client, buyer), "ESCROW_LOCKED").json()
    walked = move(client, buyer, walked, "EXPIRED").json()
    for option in (refunded, walked):
        assert option["allowed"] == [] and balance(escrow.ESCROW.format(option["id"])) == 0
    assert [entry["account"] for entry in walked["entries"]][-2] == escrow.SELLER.format(walked["seller_party_id"])


@pytest.mark.parametrize(
    "terms, field",
    [
        ({"strike_inr": 1_000}, "strike_inr"),  # far below half the value
        ({"expiry_date": in_days(0)}, "expiry_date"),
        ({"expiry_date": in_days(731)}, "expiry_date"),
    ],
)
def test_a_quote_with_bad_terms_is_422_naming_the_field(client, terms, field):
    response = client.post("/api/v1/options/quote", json={"parcel_id": parcel().id, **terms}, headers=demo("buyer"))
    assert response.status_code == 422 and [error["loc"] for error in response.json()["detail"]] == [["body", field]]


def test_unknown_and_unclear_parcels_are_not_priced(client):
    buyer = demo("buyer")
    assert client.post("/api/v1/options/quote", json={"parcel_id": 2**31 - 1}, headers=buyer).status_code == 404
    unclear = client.post("/api/v1/options/quote", json={"parcel_id": parcel("UNCLEAR").id}, headers=buyer)
    assert unclear.status_code == 422 and "too thin" in unclear.json()["detail"]


def test_an_option_is_issued_only_from_a_finished_quote_of_your_own(client):
    buyer, other = demo("buyer"), demo("developer")
    assert issue(client, buyer, "no-such-quote").status_code == 404
    assert issue(client, other, quote(client, buyer, parcel().id)).status_code == 404  # someone else's quote
    score = client.post(f"/api/v1/parcels/{parcel().id}/score", headers=demo("analyst")).json()["job_id"]
    assert issue(client, buyer, score).status_code == 404  # a finished job that is not a quote


def test_a_bayana_must_be_part_of_the_price_and_worth_something(client):
    """At twice the value for a few days the option is worth almost nothing. A clean title at half its value for two
    years is worth more than its strike: the test world's titles are too risky for that, so its quote is stored here."""
    land, buyer = parcel(), demo("buyer")
    far_out = quote(client, buyer, land.id, strike_inr=str(land.value_inr * 2), expiry_date=in_days(3))
    refused = issue(client, buyer, far_out)
    assert refused.status_code == 422 and "worth almost nothing" in refused.json()["detail"]
    real = client.get(f"/api/v1/jobs/{quote(client, buyer, land.id)}", headers=buyer).json()["result"]
    deep_in = uuid.uuid4().hex
    celery_app.backend.store_result(deep_in, real | {"lattice_inr": float(real["strike_inr"]) * 1.01}, "SUCCESS")
    refused = issue(client, buyer, deep_in)
    assert refused.status_code == 422 and "would exceed the price" in refused.json()["detail"]


def test_options_are_private_to_their_holder(client):
    option = new_option(client, demo("buyer"))
    assert client.get(f"/api/v1/options/{option['id']}", headers=demo("developer")).status_code == 404
    assert client.get(f"/api/v1/options/{option['id']}", headers=demo("admin")).status_code == 200  # admins can read
    assert move(client, demo("admin"), option, "ESCROW_LOCKED").status_code == 404  # but only the holder moves it
    mine = client.get("/api/v1/options", headers=demo("developer")).json()
    assert option["id"] not in [o["id"] for o in mine["options"]]


@pytest.mark.parametrize(
    "method, path", [("post", "/options/quote"), ("post", "/options"), ("get", "/options"), ("get", "/options/1")]
)
def test_analysts_do_not_trade(client, method, path):
    assert getattr(client, method)(f"/api/v1{path}", headers=demo("analyst")).status_code == 403
    assert getattr(client, method)(f"/api/v1{path}").status_code == 401


def test_the_faucet_funds_each_trader_once():
    seed_wallets()  # a second run: the demo users are funded already, so it adds nothing for them
    with SessionLocal() as db:
        traders = db.scalars(select(User.id).where(User.role.in_(TRADERS), User.email.endswith("@pramaan.demo")))
        for user_id in traders:
            postings = select(LedgerEntry.debit_inr).where(
                LedgerEntry.account == escrow.WALLET.format(user_id), LedgerEntry.option_id.is_(None)
            )
            assert list(db.scalars(postings)) == [STARTING_BALANCE]
        analyst = db.scalar(select(User.id).where(User.role == Role.ANALYST))
        assert balance(escrow.WALLET.format(analyst)) == 0


def test_the_whole_ledger_balances():
    """Every transaction any test wrote sums to zero, and every escrow of a finished option is empty (FR-8)."""
    with SessionLocal() as db:
        per_txn = select(LedgerEntry.txn_id).group_by(LedgerEntry.txn_id)
        unbalanced = per_txn.having(func.sum(LedgerEntry.debit_inr) != func.sum(LedgerEntry.credit_inr))
        assert db.scalar(select(func.count()).select_from(per_txn.subquery())) > 0
        assert list(db.scalars(unbalanced)) == []
        ended = db.scalars(select(Option.id).where(Option.state.in_(["EXERCISED", "REFUNDED", "EXPIRED"])))
        assert all(balance(escrow.ESCROW.format(option_id)) == 0 for option_id in ended)


def at_once(count: int, send) -> list:
    """Run `send(i)` for i in 0..count-1 on as many threads, released together by a barrier."""
    barrier = threading.Barrier(count)

    def go(i):
        barrier.wait()
        return send(i)

    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(go, range(count)))
