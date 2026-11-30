from __future__ import annotations

import json

import pytest

from fastapi.testclient import TestClient


def test_pdf_incident_report(client, auth_headers) -> None:
    """PDF report for an incident that exists in the database."""
    # First create an incident by uploading logs
    from tests.test_api_incidents import _upload_logs as _ul

    # Use analyst auth to create upload
    body = _ul(client, auth_headers, num_lines=6)
    assert body.get("status") in ("done", "failed", "queued")

    listing = client.get("/api/v1/incidents", headers=auth_headers["viewer"]).json()
    items = listing["items"]
    assert len(items) >= 1, "Expected at least one incident after upload"
    incident_id = items[0]["id"]

    # Request PDF report
    report = client.get(f"/api/v1/incidents/{incident_id}/report.pdf", headers=auth_headers["viewer"])
    assert report.status_code == 200, report.text
    assert report.headers["content-type"] == "application/pdf"


def test_pdf_daily_analytics(client, auth_headers) -> None:
    """PDF daily analytics report."""
    daily = client.get("/api/v1/analytics/daily.pdf?hours=24", headers=auth_headers["viewer"])
    assert daily.status_code == 200, daily.text
    assert daily.headers["content-type"] == "application/pdf"


def test_pdf_incident_not_found(client, auth_headers) -> None:
    """PDF report for non-existent incident returns 404."""
    missing = client.get("/api/v1/incidents/999999/report.pdf", headers=auth_headers["viewer"])
    assert missing.status_code == 404, missing.text