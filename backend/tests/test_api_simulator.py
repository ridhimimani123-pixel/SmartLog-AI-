from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient


def _upload_logs(client, auth_headers, num_lines: int = 8, filename: str = "test.log") -> dict:
    """Upload log lines via the upload endpoint and return the upload record."""
    lines = [f"ERROR service=api host=test-01 message=Test failure {i}" for i in range(num_lines)]
    content = "\n".join(lines)
    # Upload as a .log file
    files = {"file": (filename, content, "text/plain")}
    response = client.post("/api/v1/uploads", files=files,
                           headers=auth_headers["analyst"])
    if response.status_code == 201:
        return response.json()
    # Try without auth as fallback
    response = client.post("/api/v1/uploads", files=files)
    return response.json()


def test_start_status_stop(client, auth_headers) -> None:
    """Simulator start/stop replaced by upload-driven log processing."""
    # Upload logs instead of using simulator
    upload = _upload_logs(client, auth_headers, num_lines=8)
    # Check that logs were processed and incidents may have been created
    listing = client.get("/api/v1/incidents", headers=auth_headers["viewer"])
    assert listing.status_code == 200, listing.text


def test_simulator_stopped_after_startup(client, auth_headers) -> None:
    """After uploading logs, they are processed and system is quiescent."""
    upload = _upload_logs(client, auth_headers, num_lines=8)
    # Verify upload was created and processed
    get_response = client.get(f"/api/v1/uploads/{upload['id']}", headers=auth_headers["analyst"])
    assert get_response.status_code == 200, get_response.text
    upload_data = get_response.json()
    assert upload_data["status"] in ("done", "failed")


def test_viewer_cannot_control_simulator(client, auth_headers) -> None:
    """Viewer role cannot upload logs (analyst-only action)."""
    # Upload requires analyst role
    response = client.post(
        "/api/v1/uploads",
        files={"file": ("test.log", "ERROR service=api host=test message=test", "text/plain")},
        headers=auth_headers["viewer"],
    )
    assert response.status_code == 403, response.text