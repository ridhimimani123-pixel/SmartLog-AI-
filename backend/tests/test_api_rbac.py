from __future__ import annotations


def _classify(client, headers):
    return client.post(
        "/api/v1/logs/classify",
        json={"text": "deadlock detected while updating invoices", "level": "ERROR"},
        headers=headers,
    )


def test_unauthenticated_is_rejected(client) -> None:
    assert client.post("/api/v1/logs/classify", json={"text": "x"}).status_code == 401


def test_viewer_cannot_classify(client, auth_headers) -> None:
    assert _classify(client, auth_headers["viewer"]).status_code == 403


def test_analyst_and_admin_can_classify(client, auth_headers) -> None:
    assert _classify(client, auth_headers["analyst"]).status_code == 200
    assert _classify(client, auth_headers["admin"]).status_code == 200


def test_viewer_can_read_analytics(client, auth_headers) -> None:
    assert client.get("/api/v1/analytics/overview", headers=auth_headers["viewer"]).status_code == 200
    assert client.get("/api/v1/logs", headers=auth_headers["viewer"]).status_code == 200


def test_rule_creation_matrix(client, auth_headers) -> None:
    rule = {
        "name": "rbac test rule",
        "condition": {"category": "payment_issue", "count": 2, "window_seconds": 60},
        "channels": ["email"],
    }
    assert client.post("/api/v1/rules", json=rule, headers=auth_headers["viewer"]).status_code == 403
    created = client.post("/api/v1/rules", json=rule, headers=auth_headers["analyst"])
    assert created.status_code == 201, created.text
    rule_id = created.json()["id"]
    assert client.delete(f"/api/v1/rules/{rule_id}", headers=auth_headers["viewer"]).status_code == 403
    assert client.delete(f"/api/v1/rules/{rule_id}", headers=auth_headers["analyst"]).status_code == 204


def test_viewer_cannot_ack_alerts(client, auth_headers) -> None:
    # No alert exists in this fresh DB; authorisation is checked before lookup.
    assert client.post("/api/v1/alerts/1/ack", headers=auth_headers["viewer"]).status_code == 403


def test_admin_only_settings(client, auth_headers) -> None:
    assert client.get("/api/v1/admin/settings", headers=auth_headers["analyst"]).status_code == 403
    assert client.get("/api/v1/admin/settings", headers=auth_headers["admin"]).status_code == 200
    assert client.get("/api/v1/admin/audit", headers=auth_headers["viewer"]).status_code == 403


def test_retrain_requires_feedback(client, auth_headers) -> None:
    response = client.post("/api/v1/models/retrain", headers=auth_headers["admin"])
    assert response.status_code == 409
    assert "corrected logs" in response.json()["detail"]
