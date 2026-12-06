"""Sign in, sign out and "who am I" (FR-12, ARCHITECTURE §11)."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from app.config import COOKIE_SECURE
from app.models import User
from app.schemas import LoginIn, UserOut
from app.security import (
    COOKIE_NAME,
    DB,
    DUMMY_HASH,
    SESSION_SECONDS,
    CurrentUser,
    create_token,
    limit_login_attempts,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", dependencies=[Depends(limit_login_attempts)])
def login(body: LoginIn, response: Response, db: DB) -> UserOut:
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    # Unknown emails are checked against DUMMY_HASH so both failures take equally long (see security.py).
    if not verify_password(body.password, user.password_hash if user else DUMMY_HASH) or user is None:
        raise HTTPException(401, "Wrong email or password")
    # httpOnly: page scripts cannot read the token (XSS); SameSite=Lax: other sites cannot post with it (CSRF)
    response.set_cookie(
        COOKIE_NAME, create_token(user), max_age=SESSION_SECONDS, httponly=True, samesite="lax", secure=COOKIE_SECURE
    )
    return UserOut.model_validate(user)


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    # Needs no valid session, so an expired one can still be cleared
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite="lax", secure=COOKIE_SECURE)


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
