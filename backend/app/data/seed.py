"""Creates the tables, the demo accounts and their virtual wallets and the synthetic land records, trains the risk model
and scores every parcel; safe to run any number of times (FR-1–FR-4, FR-6, FR-8, FR-12, NFR-9).

Run it with `make seed` (or `python -m app.data.seed` inside the backend container). Records load only into an empty
database and the model trains only into an empty artifacts volume: change SEED or PARCEL_COUNT, then `make reset`.
"""

import time
import uuid
from decimal import Decimal

from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from app.bundle import refresh_summaries, save_bundles
from app.config import ADMIN_EMAIL, ADMIN_PASSWORD, ARTIFACTS_DIR, PARCEL_COUNT, SEED
from app.data.generator import World, generate
from app.db import SessionLocal, create_tables
from app.engines import escrow
from app.ml import train
from app.models import TRADERS, Label, LedgerEntry, Parcel, Party, RestrictedZone, Role, User
from app.security import hash_password
from app.worker import score_parcels

# The login page's one-click demo accounts. Public by design: the page shows this password,
# and frontend/src/app/login/page.tsx uses the same value. Names are synthetic (C-2).
DEMO_PASSWORD = "pramaan-demo"
DEMO_USERS = [
    ("analyst@pramaan.demo", "Asha Kulkarni", Role.ANALYST),
    ("developer@pramaan.demo", "Rohan Deshmukh", Role.DEVELOPER),
    ("buyer@pramaan.demo", "Meera Iyer", Role.BUYER),
    ("admin@pramaan.demo", "Demo Admin", Role.ADMIN),
]
STARTING_BALANCE = Decimal(250_000_000)  # ₹25 crore of virtual money for everyone who may hold options (§17: simulated)


def upsert_user(db: Session, email: str, name: str, role: Role, password: str) -> None:
    """Create the user, or reset an existing one to these values (this is what makes re-runs safe)."""
    user = db.scalar(select(User).where(User.email == email)) or User(email=email)
    user.name, user.role, user.password_hash = name, role, hash_password(password)
    db.add(user)


def seed_users() -> None:
    with SessionLocal.begin() as db:  # one transaction: all users or none
        for email, name, role in DEMO_USERS:
            upsert_user(db, email, name, role, DEMO_PASSWORD)
        upsert_user(db, ADMIN_EMAIL, "Administrator", Role.ADMIN, ADMIN_PASSWORD)


def seed_wallets() -> int:
    """Fund each user who may hold options from the platform faucet, once: a balanced posting of the starting balance
    into their wallet (§8). Returns how many wallets it funded."""
    with SessionLocal.begin() as db:
        funded = set(db.scalars(select(LedgerEntry.account).where(LedgerEntry.option_id.is_(None)).distinct()))
        wallets = [
            escrow.WALLET.format(user_id) for user_id in db.scalars(select(User.id).where(User.role.in_(TRADERS)))
        ]
        moves = [escrow.Move(wallet, escrow.FAUCET, STARTING_BALANCE, "Starting virtual balance") for wallet in wallets]
        rows = [leg for move in moves if move.debit not in funded for leg in escrow.legs([move], uuid.uuid4(), None)]
        if rows:
            db.execute(insert(LedgerEntry), rows)
    return len(rows) // 2


def seed_parcels(seed: int = SEED, count: int = PARCEL_COUNT) -> World | None:
    """Generate and bulk-load the records in one transaction; None when parcels are already loaded."""
    with SessionLocal.begin() as db:
        if db.scalar(select(Parcel.id).limit(1)):
            return None
        world = generate(seed, count)
        db.execute(insert(Party), world.parties)
        if world.zones:
            db.execute(insert(RestrictedZone), world.zones)
        # These rows arrived with their IDs, so move each ID counter past them for rows added later
        db.execute(text("SELECT setval(pg_get_serial_sequence('parties', 'id'), (SELECT max(id) FROM parties))"))
        db.execute(
            text(
                "SELECT setval(pg_get_serial_sequence('restricted_zones', 'id'), (SELECT max(id) FROM restricted_zones))"
            )
        )
        parcel_ids = save_bundles(db, world.bundles)
        refresh_summaries(db, parcel_ids)
        parcel_id = dict(zip((bundle.parcel.ulpin for bundle in world.bundles), parcel_ids))
        labels = [
            {"parcel_id": parcel_id[ulpin], "disputed": d, "is_gold": g} for ulpin, (d, g) in world.labels.items()
        ]
        db.execute(insert(Label), labels)
    return world


def seed_model() -> str:
    """Train the model when none exists yet, then score every parcel that has no score; says what it did."""
    trained = not (ARTIFACTS_DIR / "model.json").exists()
    if trained:
        train.run()
    with SessionLocal() as db:
        unscored = list(db.scalars(select(Parcel.id).where(Parcel.risk_tier.is_(None)).order_by(Parcel.id)))
    if unscored:
        score_parcels(unscored)
    return f"model {'trained' if trained else 'kept'}; {len(unscored):,} parcels scored"


if __name__ == "__main__":
    started = time.perf_counter()
    create_tables()
    seed_users()
    funded = seed_wallets()
    world = seed_parcels()
    loaded = f"{len(world.bundles):,} parcels loaded" if world else "parcels already loaded"
    print(
        f"seed: tables ready; {len(DEMO_USERS)} demo users and the admin up to date; {funded} wallets funded; ", end=""
    )
    print(f"{loaded}; {seed_model()} in {time.perf_counter() - started:.1f} s")
