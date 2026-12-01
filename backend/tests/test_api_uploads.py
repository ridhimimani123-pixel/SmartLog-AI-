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


def test_line_without_level_is_stored_as_none_in_upload(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("plain.log", "user session opened for user alice\n", "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 201, response.text
    results = client.get(
        f"/api/v1/uploads/{response.json()['id']}/results", headers=auth_headers["viewer"]
    ).json()
    # A line with no level stores None; it is never defaulted to ERROR/INFO.
    assert results["items"][0]["level"] is None


def test_csv_and_log_uploads_appear_in_upload_list(client, auth_headers) -> None:
    csv_body = "timestamp,message\n2026-11-25T10:02:00Z,ERROR database connection pool exhausted\n"
    csv_response = client.post(
        "/api/v1/uploads",
        files={"file": ("sample.csv", csv_body, "text/csv")},
        headers=auth_headers["analyst"],
    )
    assert 200 <= csv_response.status_code < 300, csv_response.text
    csv_id = csv_response.json()["id"]

    log_body = "2026-11-25T10:03:00Z WARN auth failed login attempt for user admin from 10.0.0.9\n"
    log_response = client.post(
        "/api/v1/uploads",
        files={"file": ("sample.log", log_body, "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert 200 <= log_response.status_code < 300, log_response.text
    log_id = log_response.json()["id"]

    listing = client.get("/api/v1/uploads", headers=auth_headers["viewer"])
    assert listing.status_code == 200
    listed_ids = {item["id"] for item in listing.json()["items"]}
    assert csv_id in listed_ids
    assert log_id in listed_ids


def test_csv_level_column_drives_severity(client, auth_headers) -> None:
    csv_body = "level,message\nINFO,User login successful\nERROR,User login successful\n"
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("levels.csv", csv_body, "text/csv")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 201, response.text
    results = client.get(
        f"/api/v1/uploads/{response.json()['id']}/results", headers=auth_headers["viewer"]
    ).json()
    severities = [item["severity"] for item in results["items"]]
    assert severities[0] != "High"
    assert severities[1] == "High"


def test_upload_returns_a_batch_id_and_stamps_rows(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("incident.log", SAMPLE, "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["batch_id"] == body["id"]
    results = client.get(
        f"/api/v1/uploads/{body['batch_id']}/results", headers=auth_headers["viewer"]
    ).json()
    assert results["total"] == body["rows_ok"] == 3


def test_duplicate_upload_returns_the_existing_batch(client, auth_headers) -> None:
    first = client.post(
        "/api/v1/uploads",
        files={"file": ("repeat.log", SAMPLE, "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert first.status_code == 201, first.text
    listing_before = client.get("/api/v1/uploads", headers=auth_headers["viewer"]).json()["total"]
    second = client.post(
        "/api/v1/uploads",
        files={"file": ("repeat.log", SAMPLE, "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first.json()["id"]
    listing_after = client.get("/api/v1/uploads", headers=auth_headers["viewer"]).json()["total"]
    assert listing_after == listing_before


def test_upload_batches_one_incident_for_one_burst(client, auth_headers) -> None:
    lines = "\n".join(
        f"Jun 14 15:{16 + i:02d}:01 combo sshd(pam_unix)[{30000 + i}]: "
        f"authentication failure; logname= uid=0 euid=0 tty=NODEVssh ruser= rhost=10.0.0.{i + 1} user=root"
        for i in range(40)
    )
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("burst.log", lines + "\n", "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 201, response.text
    assert response.json()["rows_ok"] == 40
    incidents = client.get(
        "/api/v1/incidents", params={"size": 50}, headers=auth_headers["viewer"]
    ).json()["items"]
    login = [item for item in incidents if item["category"] == "login_failure"]
    assert len(login) == 1, login
    assert login[0]["log_count"] == 40
    assert login[0]["window_start"].startswith("2026-06-14T15:16:01")


def test_info_and_debug_only_batch_creates_no_incidents(client, auth_headers) -> None:
    letters = ["I", "V", "D", "I", "D", "V", "I", "D"]
    lines = "\n".join(
        f"03-17 16:14:{i:02d}.294 {1700 + i} {1800 + i} {letter} "
        f"DisplayPowerController: routine refresh step {i}"
        for i, letter in enumerate(letters)
    )
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("logcat_info.log", lines + "\n", "text/plain")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 201, response.text
    assert response.json()["rows_ok"] == len(letters)
    incidents = client.get(
        "/api/v1/incidents", params={"size": 50}, headers=auth_headers["viewer"]
    ).json()["items"]
    assert incidents == []


def test_upload_rejects_unsupported_extension(client, auth_headers) -> None:
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("evil.exe", SAMPLE, "application/octet-stream")},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 400
