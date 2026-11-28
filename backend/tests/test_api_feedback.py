from __future__ import annotations


def test_confirm_and_correct_feedback(client, auth_headers) -> None:
    created = client.post(
        "/api/v1/logs/classify",
        json={"text": "deadlock detected while updating invoices", "level": "ERROR"},
        headers=auth_headers["analyst"],
    ).json()
    log_id = created["log_id"]
    predicted = created["result"]["category"]

    confirm = client.post(
        "/api/v1/feedback",
        json={"log_id": log_id, "action": "confirm"},
        headers=auth_headers["analyst"],
    )
    assert confirm.status_code == 201, confirm.text
    assert confirm.json()["predicted_category"] == predicted

    corrected = client.post(
        "/api/v1/feedback",
        json={
            "log_id": log_id,
            "action": "correct",
            "corrected_category": "database_error",
            "corrected_severity": "High",
            "note": "This was a DB deadlock, not an application bug.",
        },
        headers=auth_headers["admin"],
    )
    assert corrected.status_code == 201
    assert corrected.json()["corrected_category"] == "database_error"

    summary = client.get("/api/v1/feedback/summary", headers=auth_headers["viewer"])
    assert summary.status_code == 200
    body = summary.json()
    assert body["total"] == 2
    assert body["by_action"]["correct"] == 1
    assert body["pending_for_retrain"] == 1

    # The correction is applied to the stored prediction.
    detail = client.get(f"/api/v1/logs/{log_id}", headers=auth_headers["viewer"]).json()
    assert detail["category"] == "database_error"


def test_correction_requires_label(client, auth_headers) -> None:
    created = client.post(
        "/api/v1/logs/classify",
        json={"text": "memory usage above 90 percent", "level": "WARN"},
        headers=auth_headers["analyst"],
    ).json()
    response = client.post(
        "/api/v1/feedback",
        json={"log_id": created["log_id"], "action": "correct"},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 400


def test_viewer_cannot_submit_feedback(client, auth_headers) -> None:
    created = client.post(
        "/api/v1/logs/classify",
        json={"text": "cache miss ratio climbing", "level": "INFO"},
        headers=auth_headers["analyst"],
    ).json()
    response = client.post(
        "/api/v1/feedback",
        json={"log_id": created["log_id"], "action": "confirm"},
        headers=auth_headers["viewer"],
    )
    assert response.status_code == 403
