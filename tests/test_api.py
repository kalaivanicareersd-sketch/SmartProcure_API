"""Read-only integration tests against the existing SmartProcure database."""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_protected_endpoints_require_auth(client):
    for path in ("/api/v1/platforms", "/api/v1/categories", "/api/v1/pincodes", "/api/v1/auth/me"):
        assert client.get(path).status_code == 401
    assert client.get("/api/v1/products?pincode_id=1").status_code == 401


def test_login_rejects_invalid_email(client):
    assert client.post("/api/v1/auth/login", json={"email": "not-an-email"}).status_code == 422
    assert (
        client.post("/api/v1/auth/login", json={"email": "does-not-exist-999999@example.test"})
        .status_code
        == 401
    )
