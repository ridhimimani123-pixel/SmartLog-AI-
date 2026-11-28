from __future__ import annotations


def test_rule_fires_and_notifies(client, auth_headers) -> None:
    rule = {
        "name": "Three critical payment failures",
        "description": "Payment gateway failures in a short window",
        "condition": {
            "category": "payment_issue",
            "severity_min": "Critical",
            "count": 3,
            "window_seconds": 300,
        },
        "channels": ["email", "slack"],
    }
    created = client.post("/api/v1/rules", json=rule, headers=auth_headers["analyst"])
    assert created.status_code == 201, created.text
    rule_id = created.json()["id"]

    for order in ("88121", "88122", "88123"):
        response = client.post(
            "/api/v1/logs/classify",
            json={
                "text": f"payment gateway timeout while charging order {order}",
                "level": "CRITICAL",
            },
            headers=auth_headers["analyst"],
        )
        assert response.status_code == 200

    alerts = client.get("/api/v1/alerts", headers=auth_headers["viewer"])
    assert alerts.status_code == 200
    items = alerts.json()["items"]
    matching = [alert for alert in items if alert["rule_id"] == rule_id]
    assert matching, items
    assert matching[0]["matched_count"] >= 3
    assert matching[0]["status"] == "open"

    ack = client.post(
        f"/api/v1/alerts/{matching[0]['id']}/ack", headers=auth_headers["analyst"]
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "acked"

    notifications = client.get("/api/v1/notifications", headers=auth_headers["viewer"])
    assert notifications.status_code == 200
    payload = notifications.json()
    assert payload["total"] >= 2
    channels = {item["channel"] for item in payload["items"]}
    assert {"email", "slack"} <= channels


def test_rule_validation(client, auth_headers) -> None:
    bad = {
        "name": "bad rule",
        "condition": {"category": "payment_issue"},
        "channels": [],
    }
    assert client.post("/api/v1/rules", json=bad, headers=auth_headers["analyst"]).status_code == 422
    bad_severity = {
        "name": "bad severity",
        "condition": {"category": "payment_issue", "count": 2, "window_seconds": 60, "severity_min": "Urgent"},
        "channels": [],
    }
    assert (
        client.post("/api/v1/rules", json=bad_severity, headers=auth_headers["analyst"]).status_code
        == 422
    )
