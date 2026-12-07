"""The role matrix of ARCHITECTURE §11 on every restricted endpoint: each role it does not list gets 403, before the
request is even read, and a visitor without a session gets 401 (FR-12's acceptance test)."""

import pytest

ROLES = ("analyst", "developer", "buyer", "admin")
TRADERS = {"buyer", "developer", "admin"}
RESTRICTED = [  # (method, path, the roles §11 allows)
    ("POST", "/parcels/bundles", {"analyst", "admin"}),
    ("POST", "/parcels/1/score", {"analyst", "admin"}),
    ("POST", "/options/quote", TRADERS),
    ("POST", "/options", TRADERS),
    ("GET", "/options", TRADERS),
    ("GET", "/options/1", TRADERS),
    ("POST", "/options/1/transition", TRADERS),
    ("POST", "/assembly/check", {"developer", "admin"}),
    ("POST", "/assembly/quote", {"developer", "admin"}),
    ("GET", "/admin/stats", {"admin"}),
    ("POST", "/admin/retrain", {"admin"}),
    ("GET", "/admin/users", {"admin"}),
]


@pytest.mark.parametrize(
    ("method", "path", "role"),
    [(method, path, role) for method, path, allowed in RESTRICTED for role in ROLES if role not in allowed],
)
def test_roles_the_matrix_does_not_list_get_403(client, bearer, method, path, role):
    # An empty body and no Idempotency-Key: the role check comes first, so the request is refused before it is read
    response = client.request(method, f"/api/v1{path}", json={}, headers=bearer(role))
    assert response.status_code == 403, response.text
    assert response.json() == {"detail": "Your role cannot do this"}


@pytest.mark.parametrize(("method", "path"), [(method, path) for method, path, _ in RESTRICTED])
def test_restricted_endpoints_need_a_session(client, method, path):
    assert client.request(method, f"/api/v1{path}", json={}).status_code == 401
