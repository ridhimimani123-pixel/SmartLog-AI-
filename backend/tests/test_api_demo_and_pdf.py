"""Demo Mode (scripted, real pipeline) and the two server-side PDF reports."""

from __future__ import annotations

import time


def _wait_for_demo(client, auth_headers, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    status: dict = {}
    while time.time() < deadline:
        status = client.get("/api/v1/demo/status", headers=auth_headers["viewer"]).json()
        if not status["running"]:
            return status
        time.sleep(0.2)
    raise AssertionError(f"demo did not finish: {status}")


def test_demo_runs_every_step_and_resets(client, auth_headers, monkeypatch) -> None:
    from app.services import demo as demo_service

    monkeypatch.setattr(demo_service, "STEP_DELAY_SECONDS", 0.01)

    assert client.post("/api/v1/demo/start", headers=auth_headers["viewer"]).status_code == 403

    started = client.post("/api/v1/demo/start", headers=auth_headers["analyst"])
    assert started.status_code == 200, started.text
    assert started.json()["running"] is True

    status = _wait_for_demo(client, auth_headers)
    assert status["error"] is None, status
    assert [step["status"] for step in status["steps"]] == ["done"] * 5, status
    assert status["alert_id"] is not None
    assert status["incident_id"] is not None
    assert status["logs_written"] == 14

    alerts = client.get("/api/v1/alerts", headers=auth_headers["viewer"]).json()["items"]
    demo_alerts = [alert for alert in alerts if alert["rule"] == demo_service.DEMO_RULE_NAME]
    assert demo_alerts
    assert demo_alerts[0]["status"] == "acked"

    incident = client.get(
        f"/api/v1/incidents/{status['incident_id']}", headers=auth_headers["viewer"]
    )
    assert incident.status_code == 200
    assert incident.json()["status"] == "resolved"

    # Reset is admin-only and needs the exact confirmation phrase.
    assert (
        client.request(
            "DELETE", "/api/v1/demo/data", json={"confirm": "RESET DEMO DATA"},
            headers=auth_headers["analyst"],
        ).status_code
        == 403
    )
    assert (
        client.request(
            "DELETE", "/api/v1/demo/data", json={"confirm": "reset"},
            headers=auth_headers["admin"],
        ).status_code
        == 422
    )
    reset = client.request(
        "DELETE", "/api/v1/demo/data", json={"confirm": "RESET DEMO DATA"},
        headers=auth_headers["admin"],
    )
    assert reset.status_code == 200, reset.text
    deleted = reset.json()["deleted"]
    assert deleted["logs"] == 14
    assert deleted["rules"] == 1
    assert deleted["alerts"] >= 1

    logs = client.get("/api/v1/logs", params={"size": 100}, headers=auth_headers["viewer"]).json()
    assert all(item["source"] != "demo" for item in logs["items"])
    rules = client.get("/api/v1/rules", headers=auth_headers["viewer"]).json()["items"]
    assert all(rule["name"] != demo_service.DEMO_RULE_NAME for rule in rules)


def test_pdf_reports_are_real_documents(client, auth_headers) -> None:
    burst = client.post(
        "/api/v1/simulator/burst",
        json={"scenario": "payment_failure", "count": 6},
        headers=auth_headers["analyst"],
    )
    assert burst.status_code == 200, burst.text
    incident_id = burst.json()["incidents_created"][0]["id"]

    report = client.get(f"/api/v1/incidents/{incident_id}/report.pdf", headers=auth_headers["viewer"])
    assert report.status_code == 200, report.text
    assert report.headers["content-type"] == "application/pdf"
    assert report.content.startswith(b"%PDF")
    assert len(report.content) > 1000
    assert "attachment" in report.headers["content-disposition"]

    daily = client.get("/api/v1/analytics/daily.pdf?hours=24", headers=auth_headers["viewer"])
    assert daily.status_code == 200
    assert daily.content.startswith(b"%PDF")

    missing = client.get("/api/v1/incidents/999999/report.pdf", headers=auth_headers["viewer"])
    assert missing.status_code == 404
