from __future__ import annotations


def test_classify_returns_full_pipeline_result(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/logs/classify",
        json={
            "text": "payment gateway timeout while charging order 88121",
            "level": "CRITICAL",
            "service": "payments",
            "explain": True,
        },
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["log_id"] and body["prediction_id"]
    result = body["result"]
    for key in (
        "category",
        "confidence",
        "band",
        "severity",
        "stage_used",
        "top3",
        "trail",
        "explanation",
        "similar",
        "latency_ms",
        "abstained",
        "probability",
        "margin",
        "entropy",
        "ood_distance",
    ):
        assert key in result, key
    assert len(result["top3"]) == 3
    assert result["trail"], "stage trail must not be empty"
    assert result["category"] == "payment_issue"
    assert result["severity"] in {"High", "Critical"}


def test_classify_does_not_persist_when_disabled(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/logs/classify",
        json={"text": "disk usage at 81 percent", "level": "WARN", "persist": False},
        headers=auth_headers["admin"],
    )
    assert response.status_code == 200
    assert response.json()["log_id"] is None


def test_log_list_can_follow_arrival_order(client, auth_headers) -> None:
    # Delivered in a different order than their own timestamps, which is what a
    # replayed or batched file looks like.
    lines = [
        "2026-01-02T00:00:00Z ERROR arrival order marker bravo",
        "2026-01-03T00:00:00Z ERROR arrival order marker charlie",
        "2026-01-01T00:00:00Z ERROR arrival order marker alpha",
    ]
    response = client.post(
        "/api/v1/ingest",
        json={"system": "order-test", "lines": lines},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["stored"] == len(lines)

    default = client.get(
        "/api/v1/logs",
        params={"system": "order-test", "size": 10},
        headers=auth_headers["viewer"],
    ).json()["items"]
    # Default sorting is unchanged: newest event time first.
    assert [item["raw_text"].rsplit(" ", 1)[-1] for item in default] == [
        "charlie",
        "bravo",
        "alpha",
    ]

    ingested = client.get(
        "/api/v1/logs",
        params={"system": "order-test", "size": 10, "order": "ingested"},
        headers=auth_headers["viewer"],
    ).json()["items"]
    # Arrival order: the last line written comes first.
    assert [item["raw_text"].rsplit(" ", 1)[-1] for item in ingested] == [
        "alpha",
        "charlie",
        "bravo",
    ]
    assert [item["id"] for item in ingested] == sorted(
        (item["id"] for item in ingested), reverse=True
    )


def test_list_and_detail(client, auth_headers) -> None:
    created = client.post(
        "/api/v1/logs/classify",
        json={"text": "deadlock detected while updating invoices", "level": "ERROR"},
        headers=auth_headers["analyst"],
    ).json()
    log_id = created["log_id"]

    listing = client.get(
        "/api/v1/logs",
        params={"category": created["result"]["category"], "size": 10},
        headers=auth_headers["viewer"],
    )
    assert listing.status_code == 200
    payload = listing.json()
    assert payload["total"] >= 1
    assert any(item["id"] == log_id for item in payload["items"])

    detail = client.get(f"/api/v1/logs/{log_id}", headers=auth_headers["viewer"])
    assert detail.status_code == 200
    body = detail.json()
    assert body["prediction"]["stage_trail"]
    assert "category" in body["prediction"]

    missing = client.get("/api/v1/logs/999999", headers=auth_headers["viewer"])
    assert missing.status_code == 404
