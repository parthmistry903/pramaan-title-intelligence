"""Auth API: login, me, logout, 401, 403 by role, 429 on the rate limits, no traceback in an error, and health (FR-12,
NFR-8, NFR-9)."""

import time
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.config import JWT_SECRET
from app.data.seed import DEMO_PASSWORD, DEMO_USERS
from app.main import app
from app.models import Role
from app.security import LOGIN_LIMIT, WRITE_LIMIT, require_roles

ANALYST = "analyst@pramaan.demo"


def login(client, email=ANALYST, password=DEMO_PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


# P1 has no role-restricted endpoint yet, so the tests add one to check require_roles itself
@app.get("/api/v1/test/admin-only", dependencies=[Depends(require_roles(Role.ADMIN))])
def admin_only() -> dict:
    return {"ok": True}


@app.get("/api/v1/test/crash")
def crash() -> dict:
    raise RuntimeError("connection string postgresql://pramaan:secret@db")  # what a stack trace could leak


def test_login_sets_a_safe_session_cookie_and_me_returns_the_user(client):
    response = login(client)
    assert response.status_code == 200
    assert response.json() == {
        "id": response.json()["id"],
        "email": ANALYST,
        "name": "Asha Kulkarni",
        "role": "ANALYST",
    }
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("pramaan_session=")
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Max-Age=28800" in cookie
    assert client.get("/api/v1/auth/me").json()["email"] == ANALYST


def test_email_is_case_insensitive(client):
    assert login(client, email="  Analyst@Pramaan.Demo ").status_code == 200


def test_wrong_password_and_unknown_email_get_the_same_401(client):
    wrong_password = login(client, password="not-the-password")
    unknown_email = login(client, email="nobody@pramaan.demo")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {"detail": "Wrong email or password"}
    assert "set-cookie" not in wrong_password.headers


def test_invalid_body_gets_422_naming_the_field(client):
    response = client.post("/api/v1/auth/login", json={"email": ANALYST})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]


def test_me_without_a_session_is_401(client):
    assert client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        jwt.encode({"sub": "1", "exp": datetime.now(UTC) + timedelta(hours=1)}, "x" * 32, algorithm="HS256"),
        jwt.encode({"sub": "1", "exp": datetime.now(UTC) - timedelta(seconds=1)}, JWT_SECRET, algorithm="HS256"),
        jwt.encode({"sub": "999999", "exp": datetime.now(UTC) + timedelta(hours=1)}, JWT_SECRET, algorithm="HS256"),
    ],
    ids=["garbage", "wrong-secret", "expired", "deleted-user"],
)
def test_bad_tokens_are_401(client, token):
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    client.cookies.set("pramaan_session", token)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_bearer_token_works_for_scripts(client):
    token = login(client).cookies["pramaan_session"]
    client.cookies.clear()
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200 and response.json()["role"] == "ANALYST"


def test_logout_clears_the_session(client):
    login(client)
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 204
    assert 'pramaan_session=""' in response.headers["set-cookie"] and "Max-Age=0" in response.headers["set-cookie"]
    assert client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize("email, role", [(email, role) for email, _, role in DEMO_USERS])
def test_role_check_allows_only_listed_roles(client, email, role):
    assert login(client, email=email).status_code == 200
    expected = 200 if role == Role.ADMIN else 403
    assert client.get("/api/v1/test/admin-only").status_code == expected


def test_role_check_needs_a_session_first(client):
    assert client.get("/api/v1/test/admin-only").status_code == 401


def test_login_rate_limit_returns_429(client, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)  # freeze the clock so all attempts share one window
    for _ in range(LOGIN_LIMIT):
        assert login(client, password="guess").status_code == 401
    response = login(client)  # even the right password is refused until the window ends
    assert response.status_code == 429
    assert response.headers["retry-after"] == "60"


def test_writes_are_limited_per_client_and_reads_are_not(client, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
    for _ in range(WRITE_LIMIT):
        assert client.post("/api/v1/auth/logout").status_code == 204  # the cheapest write: needs no session
    refused = client.post("/api/v1/auth/logout")
    assert refused.status_code == 429 and refused.headers["retry-after"] == "60"
    assert client.get("/api/v1/health").status_code == 200


def test_an_unexpected_error_answers_500_without_its_traceback():
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/test/crash")
    assert response.status_code == 500 and response.text == "Internal Server Error"


def test_health_reports_database_and_redis(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}
