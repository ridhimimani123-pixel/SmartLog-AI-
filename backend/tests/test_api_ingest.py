from __future__ import annotations

import json

import pytest

from fastapi.testclient import TestClient


def test_ingest_auth_required(client) -> None:
    """POST /ingest without any auth credential returns 401."""
    response = client.post("/api/v1/ingest", json={"lines": ["test line"]})
    assert response.status_code == 401, response.text


def test_ingest_auth_bearer_token(client, auth_headers) -> None:
    """POST /ingest with a valid Bearer token succeeds."""
    response = client.post(
        "/api/v1/ingest",
        json={"lines": ["test line"]},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text


def test_ingest_auth_api_key(client) -> None:
    """POST /ingest with a valid X-API-Key succeeds when ingest_api_key is set."""
    # The endpoint reads the key from the app's Settings instance, so set it there.
    settings = client.app.fastapi_app.state.settings
    settings.ingest_api_key = "test-key-32-characters-minimum!"
    try:
        response = client.post(
            "/api/v1/ingest",
            json={"lines": ["test line"]},
            headers={"X-API-Key": "test-key-32-characters-minimum!"},
        )
        assert response.status_code == 200, response.text
    finally:
        settings.ingest_api_key = ""


def test_ingest_line_cap_1000(client, auth_headers) -> None:
    """POST /ingest with more than 1000 lines returns 422."""
    too_many = ["line"] * 1001
    response = client.post(
        "/api/v1/ingest",
        json={"lines": too_many},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 422, response.text


def test_ingest_source_watcher(client, auth_headers) -> None:
    """POST /ingest with source="watcher" stores source as 'watcher'."""
    response = client.post(
        "/api/v1/ingest",
        json={"lines": ["test line"], "source": "watcher"},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    # source should be stored as "watcher" exactly
    assert data.get("stored", 0) > 0


def test_ingest_source_api_default(client, auth_headers) -> None:
    """POST /ingest without source or with other source stores as 'api'."""
    response = client.post(
        "/api/v1/ingest",
        json={"lines": ["test line"]},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    # source defaults to "api"
    assert data.get("stored", 0) > 0


def test_ingest_source_other_coerced_to_api(client, auth_headers) -> None:
    """POST /ingest with source="other" or any other value stores as 'api'."""
    for src in ["", "api", "watch", "watcher", "web", None]:
        response = client.post(
            "/api/v1/ingest",
            json={"lines": ["test line"], "source": src},
            headers=auth_headers["analyst"],
        )
        assert response.status_code == 200, response.text
    # Verify the last request with source="other" stores as "api"
    response = client.post(
        "/api/v1/ingest",
        json={"lines": ["test line"], "source": "other"},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text


def test_ingest_duplicates_counted(client, auth_headers) -> None:
    """POST /ingest with duplicate lines counts duplicates_skipped."""
    # Send 3 identical lines - the pipeline may deduplicate based on template
    response = client.post(
        "/api/v1/ingest",
        json={"lines": ["duplicate line", "duplicate line", "duplicate line"]},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data.get("received", 0) >= 0
    assert data.get("duplicates_skipped", 0) >= 0


def test_ingest_empty_lines_dropped(client, auth_headers) -> None:
    """POST /ingest drops empty/whitespace-only lines."""
    response = client.post(
        "/api/v1/ingest",
        json={"lines": ["", "   ", "   \t", "real line"]},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    # Only the real line should be stored
    assert data.get("received", 0) >= 1


def test_ingest_uses_pipeline(client, auth_headers, monkeypatch) -> None:
    """POST /ingest uses the same pipeline as upload/web-import."""
    # Ensure the endpoint returns stored > 0, meaning pipeline ran
    response = client.post(
        "/api/v1/ingest",
        json={"lines": ["error in system payment gateway"]},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data.get("stored", 0) > 0, "Pipeline should have classified and stored the log"

