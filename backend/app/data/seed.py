"""Creates the tables and the demo accounts; safe to run any number of times (FR-12, NFR-9).

Run it with `make seed` (or `python -m app.data.seed` inside the backend container).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import ADMIN_EMAIL, ADMIN_PASSWORD
from app.db import SessionLocal, create_tables
from app.models import Role, User
from app.security import hash_password

# The login page's one-click demo accounts. Public by design: the page shows this password,
# and frontend/src/app/login/page.tsx uses the same value. Names are synthetic (C-2).
DEMO_PASSWORD = "pramaan-demo"
DEMO_USERS = [
    ("analyst@pramaan.demo", "Asha Kulkarni", Role.ANALYST),
    ("developer@pramaan.demo", "Rohan Deshmukh", Role.DEVELOPER),
    ("buyer@pramaan.demo", "Meera Iyer", Role.BUYER),
    ("admin@pramaan.demo", "Demo Admin", Role.ADMIN),
]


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


if __name__ == "__main__":
    create_tables()
    seed_users()
    print(f"seed: tables ready; {len(DEMO_USERS)} demo users and the admin are up to date")
