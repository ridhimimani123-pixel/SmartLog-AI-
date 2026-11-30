from __future__ import annotations


def test_health_and_ready(client) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["model_loaded"] is True


def test_login_and_me(client) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@smartlog.ai", "password": "Admin@123"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["user"]["role"] == "admin"
    assert payload["expires_in"] == 3600
    headers = {"Authorization": f"Bearer {payload['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "admin@smartlog.ai"


def test_login_rejects_bad_password(client) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@smartlog.ai", "password": "wrong-password"},
    )
    assert response.status_code == 401


def test_me_requires_token(client) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401


def test_register_and_refresh(client) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "new.user@example.com",
            "password": "StrongPass1",
            "full_name": "New User",
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["user"]["role"] == "viewer"
    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": payload["refresh_token"]}
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["user"]["email"] == "new.user@example.com"

    duplicate = client.post(
        "/api/v1/auth/register",
        json={
            "email": "new.user@example.com",
            "password": "StrongPass1",
            "full_name": "New User",
        },
    )
    assert duplicate.status_code == 409


def test_metrics_are_served_verbatim(client, auth_headers) -> None:
    response = client.get("/api/v1/models/metrics", headers=auth_headers["viewer"])
    assert response.status_code == 200
    payload = response.json()
    assert payload["test"]["accuracy"] == 0.912
    assert "v1_frozen_rule" in payload
    assert payload["novelty_sensitivity"]["default_id"] == "balanced"


def test_model_runs_include_seeded_run(client, auth_headers) -> None:
    response = client.get("/api/v1/models/runs", headers=auth_headers["viewer"])
    assert response.status_code == 200
    items = response.json()["items"]
    assert items and items[0]["version"] == "v2-final"
    assert items[0]["is_active"] is True
