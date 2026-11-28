from __future__ import annotations

SAMPLE = "\n".join(
    [
        "2026-11-25T10:00:00Z ERROR payments payment gateway timeout for order 5521",
        "2026-11-25T10:00:05Z ERROR database deadlock detected on table invoices",
        "2026-11-25T10:00:09Z WARN auth failed login attempt for user admin from 10.0.0.9",
    ]
)


def test_upload_processes_every_line(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("incident.log", SAMPLE, "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["rows_total"] == 3
    assert body["rows_ok"] == 3
    assert body["rows_failed"] == 0
    assert body["status"] == "done"
    assert body["summary"]["categories"]

    results = client.get(
        f"/api/v1/uploads/{body['id']}/results", headers=auth_headers["viewer"]
    )
    assert results.status_code == 200
    assert results.json()["total"] == 3

    export = client.get(
        f"/api/v1/uploads/{body['id']}/export.csv", headers=auth_headers["viewer"]
    )
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    assert "category" in export.text.splitlines()[0]


def test_csv_upload_uses_longest_cell(client, auth_headers) -> None:
    csv_body = "timestamp,message\n2026-11-25T10:01:00Z,ERROR database connection pool exhausted\n"
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("logs.csv", csv_body, "text/csv")},
        headers=auth_headers["admin"],
    )
    assert response.status_code == 201
    assert response.json()["rows_ok"] == 1


def test_line_without_level_stays_error_in_upload(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("plain.log", "user session opened for user alice\n", "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 201, response.text
    results = client.get(
        f"/api/v1/uploads/{response.json()['id']}/results", headers=auth_headers["viewer"]
    ).json()
    assert results["items"][0]["level"] == "ERROR"


def test_upload_rejects_unsupported_extension(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("evil.exe", SAMPLE, "application/octet-stream")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 400
