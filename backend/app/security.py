"""Passwords, the JWT session (cookie or Bearer), role checks and the rate limits (FR-12, NFR-8)."""

import asyncio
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
# Requests that change something (anything but GET) per IP per minute. The demo accounts are public, so this bounds how
# fast one client can add records or queue jobs; a person clicking through the app makes a few a minute
WRITE_LIMIT = 120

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


def rate_limit(name: str, request: Request, limit: int, message: str) -> None:
    """Fixed-window rate limit in Redis: at most `limit` requests per client IP per minute, else 429 (NFR-8)."""
    now = int(time.time())
    key = f"ratelimit:{name}:{request.client.host if request.client else 'unknown'}:{now // 60}"
    count, _ = redis_client.pipeline().incr(key).expire(key, 60).execute()
    if count > limit:
        raise HTTPException(429, message, {"Retry-After": str(60 - now % 60)})  # seconds until the next window


def limit_login_attempts(request: Request) -> None:
    rate_limit("login", request, LOGIN_LIMIT, "Too many sign-in attempts. Try again in a minute.")


async def limit_writes(request: Request) -> None:
    """Every route's dependency (main.py): a request that changes something counts against WRITE_LIMIT. Async, so a read
    costs nothing (a sync dependency would take a thread-pool trip on every request); the Redis call runs off the loop."""
    if request.method != "GET":
        message = "Too many changes in a minute. Try again shortly."
        await asyncio.to_thread(rate_limit, "write", request, WRITE_LIMIT, message)
