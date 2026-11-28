from __future__ import annotations


def _burst(client, auth_headers, scenario: str = "db_outage", count: int = 6) -> dict:
    response = client.post(
        "/api/v1/simulator/burst",
        json={"scenario": scenario, "count": count},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_burst_creates_correlated_incident(client, auth_headers) -> None:
    body = _burst(client, auth_headers)
    assert body["logs_written"] == 6
    assert len(body["incidents_created"]) >= 1

    listing = client.get("/api/v1/incidents", headers=auth_headers["viewer"])
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert items
    incident = items[0]
    assert incident["log_count"] >= 4
    assert incident["services"]


def test_incident_detail_update_comment_and_summary(client, auth_headers) -> None:
    _burst(client, auth_headers, "payment_failure", 6)
    incidents = client.get("/api/v1/incidents", headers=auth_headers["viewer"]).json()["items"]
    incident_id = incidents[0]["id"]

    detail = client.get(f"/api/v1/incidents/{incident_id}", headers=auth_headers["viewer"])
    assert detail.status_code == 200
    body = detail.json()
    assert body["logs"] and body["logs"][0]["raw_text"]
    assert "affected_services" in body

    updated = client.patch(
        f"/api/v1/incidents/{incident_id}",
        json={"status": "investigating", "assignee_id": 2},
        headers=auth_headers["analyst"],
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "investigating"

    comment = client.post(
        f"/api/v1/incidents/{incident_id}/comments",
        json={"body": "Checking payment gateway latency dashboards."},
        headers=auth_headers["analyst"],
    )
    assert comment.status_code == 201
    assert comment.json()["author"]

    summary = client.post(
        f"/api/v1/incidents/{incident_id}/summarize", headers=auth_headers["analyst"]
    )
    assert summary.status_code == 200
    assert summary.json()["root_cause"]
    assert summary.json()["remediation"]


def test_incident_404(client, auth_headers) -> None:
    assert client.get("/api/v1/incidents/999", headers=auth_headers["viewer"]).status_code == 404
