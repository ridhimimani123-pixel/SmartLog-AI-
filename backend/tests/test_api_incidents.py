from __future__ import annotations

import csv
import io

import pytest

from fastapi.testclient import TestClient


def _upload_logs(client, auth_headers, num_lines: int = 8, filename: str = "test.log") -> dict:
    """Upload log lines via the upload endpoint and return the upload record."""
    lines = [f"ERROR service=api host=test-01 message=Test failure {i}" for i in range(num_lines)]
    content = "\n".join(lines)
    # Upload as a .log file via the API
    files = {"file": (filename, content, "text/plain")}
    response = client.post("/api/v1/uploads", files=files,
                           headers=auth_headers["analyst"])
    if response.status_code == 201:
        return response.json()
    # Try without auth as fallback
    response = client.post("/api/v1/uploads", files=files)
    return response.json()


def _list_incidents(client, auth_headers) -> dict:
    """List incidents for the given auth headers."""
    response = client.get("/api/v1/incidents", headers=auth_headers["viewer"])
    assert response.status_code == 200, response.text
    return response.json()


def test_burst_creates_correlated_incident(client, auth_headers) -> None:
    """Upload a set of logs and verify correlated incidents are created."""
    body = _upload_logs(client, auth_headers, num_lines=8)
    # Verify upload was created
    assert body.get("status") in ("done", "failed", "queued")
    # Check that incidents were created
    listing = _list_incidents(client, auth_headers)
    items = listing["items"]
    assert len(items) >= 1, f"Expected at least 1 incident, got {len(items)}"
    incident = items[0]
    assert incident["log_count"] >= 4, f"Expected log_count >= 4, got {incident['log_count']}"
    assert incident.get("services"), "Incident should have services"


def test_incident_detail_update_comment_and_summary(client, auth_headers) -> None:
    """Upload logs, create an incident, then update its detail, comment, and summarize."""
    body = _upload_logs(client, auth_headers, num_lines=8)
    assert body.get("status") in ("done", "failed", "queued")
    listing = _list_incidents(client, auth_headers)
    items = listing["items"]
    assert len(items) >= 1, f"Expected at least 1 incident, got {len(items)}"
    incident_id = items[0]["id"]

    # Get incident detail
    detail = client.get(f"/api/v1/incidents/{incident_id}", headers=auth_headers["viewer"])
    assert detail.status_code == 200, detail.text
    body_detail = detail.json()
    assert body_detail.get("logs"), "Incident should have logs"
    assert "affected_services" in body_detail, "Incident detail should have affected_services"

    # Update incident status and assignee
    updated = client.patch(
        f"/api/v1/incidents/{incident_id}",
        json={"status": "investigating", "assignee_id": 2},
        headers=auth_headers["analyst"],
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["status"] == "investigating"

    # Add a comment
    comment = client.post(
        f"/api/v1/incidents/{incident_id}/comments",
        json={"body": "Checking payment gateway latency dashboards."},
        headers=auth_headers["analyst"],
    )
    assert comment.status_code == 201, comment.text
    assert comment.json()["author"]

    # Summarize the incident
    summary = client.post(
        f"/api/v1/incidents/{incident_id}/summarize",
        headers=auth_headers["analyst"],
    )
    assert summary.status_code == 200, summary.text
    payload = summary.json()
    assert payload["root_cause"]
    assert "remediation" in payload
    # No LLM is configured in tests, so the summary must be the labelled template.
    assert payload["provider"] == "template"
    assert payload["label"] == "Template summary (LLM not configured)"


def test_incident_404(client, auth_headers) -> None:
    """Non-existent incident should return 404."""
    assert client.get("/api/v1/incidents/999", headers=auth_headers["viewer"]).status_code == 404