from __future__ import annotations

import time


def test_start_status_stop(client, auth_headers) -> None:
    started = client.post(
        "/api/v1/simulator/start",
        json={"interval_seconds": 0.15},
        headers=auth_headers["analyst"],
    )
    assert started.status_code == 200, started.text
    assert started.json()["running"] is True

    time.sleep(0.9)

    status = client.get("/api/v1/simulator/status", headers=auth_headers["viewer"])
    assert status.status_code == 200
    body = status.json()
    assert body["running"] is True
    assert body["emitted"] > 0
    assert body["ticks"] >= 1

    stopped = client.post("/api/v1/simulator/stop", headers=auth_headers["analyst"])
    assert stopped.status_code == 200
    assert stopped.json()["running"] is False

    logs = client.get("/api/v1/logs", headers=auth_headers["viewer"])
    assert logs.json()["total"] >= 1


def test_simulator_stopped_after_startup(client, auth_headers) -> None:
    status = client.get("/api/v1/simulator/status", headers=auth_headers["viewer"])
    assert status.status_code == 200
    body = status.json()
    assert body["running"] is False
    assert body["emitted"] == 0
    assert body["ticks"] == 0


def test_viewer_cannot_control_simulator(client, auth_headers) -> None:
    assert client.post("/api/v1/simulator/start", headers=auth_headers["viewer"]).status_code == 403
    assert client.post("/api/v1/simulator/stop", headers=auth_headers["viewer"]).status_code == 403
