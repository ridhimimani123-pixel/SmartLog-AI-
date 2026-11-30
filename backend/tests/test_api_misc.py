from __future__ import annotations


def test_analytics_endpoints_are_database_backed(client, auth_headers) -> None:
    for order in ("7001", "7002"):
        client.post(
            "/api/v1/logs/classify",
            json={"text": f"payment gateway timeout for order {order}", "level": "ERROR"},
            headers=auth_headers["analyst"],
        )
    overview = client.get("/api/v1/analytics/overview", headers=auth_headers["viewer"])
    assert overview.status_code == 200
    body = overview.json()
    assert body["total_logs"] == 2
    assert body["total_predictions"] == 2

    for path, key in (
        ("/api/v1/analytics/timeseries", "points"),
        ("/api/v1/analytics/heatmap", "cells"),
        ("/api/v1/analytics/categories", "items"),
        ("/api/v1/analytics/severity", "items"),
        ("/api/v1/analytics/pipeline-stages", "items"),
    ):
        response = client.get(path, headers=auth_headers["viewer"])
        assert response.status_code == 200, (path, response.text)
        assert key in response.json()

    latency = client.get("/api/v1/analytics/latency", headers=auth_headers["viewer"])
    assert latency.status_code == 200
    assert latency.json()["samples"] == 2


def test_chat_is_grounded_and_persisted(client, auth_headers) -> None:
    first = client.post(
        "/api/v1/chat",
        json={"message": "What incidents are open right now?"},
        headers=auth_headers["analyst"],
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["answer"]
    assert body["provider"] == "mock"
    assert body["session_id"]

    follow_up = client.post(
        "/api/v1/chat",
        json={"message": "And the most severe one?", "session_id": body["session_id"]},
        headers=auth_headers["analyst"],
    )
    assert follow_up.status_code == 200

    session = client.get(
        f"/api/v1/chat/sessions/{body['session_id']}", headers=auth_headers["analyst"]
    )
    assert session.status_code == 200
    assert len(session.json()["messages"]) == 4


def test_admin_settings_and_audit(client, auth_headers) -> None:
    client.post(
        "/api/v1/logs/classify",
        json={"text": "disk usage at 95 percent", "level": "WARN"},
        headers=auth_headers["analyst"],
    )
    updated = client.put(
        "/api/v1/admin/settings",
        json={"values": {"theme_default": "dark"}},
        headers=auth_headers["admin"],
    )
    assert updated.status_code == 200
    listed = client.get("/api/v1/admin/settings", headers=auth_headers["admin"])
    assert any(row["key"] == "theme_default" for row in listed.json()["items"])

    rejected = client.put(
        "/api/v1/admin/settings",
        json={"values": {"not_a_key": 1}},
        headers=auth_headers["admin"],
    )
    assert rejected.status_code == 422

    audit = client.get("/api/v1/admin/audit", headers=auth_headers["admin"])
    assert audit.status_code == 200
    actions = {row["action"] for row in audit.json()["items"]}
    assert "log.classify" in actions
    assert "settings.update" in actions


def test_anomaly_cluster_endpoints_without_run(client, auth_headers) -> None:
    clusters = client.get("/api/v1/anomalies/clusters", headers=auth_headers["viewer"])
    assert clusters.status_code == 200
    assert clusters.json()["run"] is None

    scatter = client.get("/api/v1/anomalies/scatter", headers=auth_headers["viewer"])
    assert scatter.status_code == 404

    recluster = client.post(
        "/api/v1/anomalies/recluster",
        json={"eps": None, "min_samples": None},
        headers=auth_headers["analyst"],
    )
    assert recluster.status_code == 400


def test_model_curve(client, auth_headers) -> None:
    response = client.get(
        "/api/v1/models/curve", params={"kind": "reliability"}, headers=auth_headers["viewer"]
    )
    assert response.status_code == 200
    assert isinstance(response.json(), dict)
    bad = client.get(
        "/api/v1/models/curve", params={"kind": "nope"}, headers=auth_headers["viewer"]
    )
    assert bad.status_code == 400
