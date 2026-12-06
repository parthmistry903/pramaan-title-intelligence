"""Passwords, the JWT session (cookie or Bearer), role checks and the login rate limit (FR-12, NFR-8)."""

import time
from datetime import UTC, datetime, timedelta
from typing import Annotated

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import JWT_SECRET
from app.db import get_db, redis_client
from app.models import Role, User

COOKIE_NAME = "pramaan_session"
SESSION_SECONDS = 8 * 3600  # one working day; the cookie and the token expire together (NFR-8)
LOGIN_LIMIT = 10  # login attempts per IP per minute: slows password guessing, never bothers a person

# Login checks unknown emails against this hash too, so a wrong email and a wrong password take
# the same time and the response time cannot reveal which accounts exist.
DUMMY_HASH = "$2b$12$ibGoBFpejVCd1OFHaTw9h./xVgkdejvylQ89wp2KEg4Xb6wWlAiRm"

# Declared as FastAPI security schemes so /docs shows both ways to sign in
cookie_scheme = APIKeyCookie(name=COOKIE_NAME, auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)

DB = Annotated[Session, Depends(get_db)]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:  # bcrypt refuses passwords longer than 72 bytes
        return False


def create_token(user: User) -> str:
    expires = datetime.now(UTC) + timedelta(seconds=SESSION_SECONDS)
    return jwt.encode({"sub": str(user.id), "exp": expires}, JWT_SECRET, algorithm="HS256")


def current_user(
    db: DB,
    cookie: Annotated[str | None, Depends(cookie_scheme)],
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> User:
    """The signed-in user, from a Bearer header (scripts, tests) or the session cookie (browser); else 401."""
    token = bearer.credentials if bearer else cookie
    try:
        claims = jwt.decode(token or "", JWT_SECRET, algorithms=["HS256"], options={"require": ["exp", "sub"]})
        user = db.get(User, int(claims["sub"]))
    except (jwt.InvalidTokenError, ValueError):  # bad signature, expired, malformed, or a non-numeric id
        user = None
    if user is None:
        raise HTTPException(401, "Not signed in")
    # End this read now. The route runs in a separate thread-pool call, and requests that kept their connection while
    # waiting for a thread deadlocked the pool under load (P3's k6 test: 40 requests hung 30 s, then failed)
    db.commit()
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_roles(*roles: Role):
    """Route dependency: 403 unless the signed-in user has one of `roles` (FR-12)."""

    def check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Your role cannot do this")
        return user

    return check


def limit_login_attempts(request: Request) -> None:
    """Fixed-window rate limit in Redis: at most LOGIN_LIMIT attempts per client IP per minute (NFR-8)."""
    now = int(time.time())
    key = f"ratelimit:login:{request.client.host if request.client else 'unknown'}:{now // 60}"
    count, _ = redis_client.pipeline().incr(key).expire(key, 60).execute()
    if count > LOGIN_LIMIT:
        retry_after = str(60 - now % 60)  # seconds until the next window starts
        raise HTTPException(429, "Too many sign-in attempts. Try again in a minute.", {"Retry-After": retry_after})
