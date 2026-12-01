"""Phase 7a Web Import: SSRF/robots/size guards, extraction and RBAC.

No test touches the network: ``httpx.MockTransport`` is injected through
``web_ingest._make_client`` and every URL is a public numeric address so
``getaddrinfo`` never needs DNS.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.services import web_ingest

FIXTURES = Path(__file__).parent / "fixtures" / "web"
PUBLIC_URL = "http://93.184.216.34/logs.txt"
PUBLIC_HTML = "http://93.184.216.34/incident.html"


def _install(monkeypatch: pytest.MonkeyPatch, routes: dict[str, object], robots: str = "User-agent: *\nAllow: /\n") -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots, headers={"content-type": "text/plain"})
        route = routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, text="not found", headers={"content-type": "text/plain"})
        if callable(route):
            return route()
        return route  # type: ignore[return-value]

    monkeypatch.setattr(
        web_ingest,
        "_make_client",
        lambda: httpx.Client(
            transport=httpx.MockTransport(handler), follow_redirects=False
        ),
    )


def _text_route(body: str, content_type: str = "text/plain") -> object:
    return lambda: httpx.Response(200, text=body, headers={"content-type": content_type})


# ------------------------------------------------------------------ extraction
def test_extraction_reads_pre_blocks_and_drops_scripts(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/incident.html": _text_route(FIXTURES.joinpath("sample.html").read_text(), "text/html")})
    response = client.post(
        "/api/v1/web/preview", json={"url": PUBLIC_HTML}, headers=auth_headers["analyst"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["line_count"] == 3
    assert body["robots_allowed"] is True
    assert body["content_type"] == "text/html"
    assert "database deadlock" in body["lines"][0]
    assert all("must never be imported" not in line for line in body["lines"])


def test_extraction_reads_plain_text_lines(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/logs.txt": _text_route(FIXTURES.joinpath("sample.txt").read_text())})
    response = client.post(
        "/api/v1/web/preview", json={"url": PUBLIC_URL}, headers=auth_headers["admin"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["line_count"] == 3
    assert body["lines"][1].startswith("2026-11-27T10:00:04Z CRITICAL")
    assert body["lines"][-1].endswith("near capacity")
    assert "" not in body["lines"]


def test_preview_saves_nothing(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/logs.txt": _text_route(FIXTURES.joinpath("sample.txt").read_text())})
    before = client.get("/api/v1/logs", headers=auth_headers["viewer"]).json()["total"]
    assert (
        client.post(
            "/api/v1/web/preview", json={"url": PUBLIC_URL}, headers=auth_headers["analyst"]
        ).status_code
        == 200
    )
    after = client.get("/api/v1/logs", headers=auth_headers["viewer"]).json()["total"]
    assert before == after


# ------------------------------------------------------------------ SSRF guard
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/logs.txt",
        "http://10.1.2.3/logs.txt",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost/logs.txt",
    ],
)
def test_ssrf_blocks_local_targets(client, auth_headers, url: str) -> None:
    response = client.post(
        "/api/v1/web/preview", json={"url": url}, headers=auth_headers["analyst"]
    )
    assert response.status_code == 400, response.text
    assert "Blocked address" in response.json()["detail"]


def test_ssrf_blocks_redirect_to_private_address(monkeypatch, client, auth_headers) -> None:
    _install(
        monkeypatch,
        {
            "/redirect": lambda: httpx.Response(
                302, headers={"location": "http://10.0.0.5/secret"}
            )
        },
    )
    response = client.post(
        "/api/v1/web/preview",
        json={"url": "http://93.184.216.34/redirect"},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 400, response.text
    assert "Blocked address" in response.json()["detail"]


def test_robots_txt_refusal(monkeypatch, client, auth_headers) -> None:
    _install(
        monkeypatch,
        {"/logs.txt": _text_route(FIXTURES.joinpath("sample.txt").read_text())},
        robots="User-agent: *\nDisallow: /\n",
    )
    response = client.post(
        "/api/v1/web/preview", json={"url": PUBLIC_URL}, headers=auth_headers["analyst"]
    )
    assert response.status_code == 403, response.text
    assert "robots.txt" in response.json()["detail"]


def test_size_cap(monkeypatch, client, auth_headers) -> None:
    payload = b"x" * (web_ingest.MAX_BYTES + 1)
    _install(
        monkeypatch,
        {
            "/logs.txt": lambda: httpx.Response(
                200, content=payload, headers={"content-type": "text/plain"}
            )
        },
    )
    response = client.post(
        "/api/v1/web/preview", json={"url": PUBLIC_URL}, headers=auth_headers["analyst"]
    )
    assert response.status_code == 413, response.text
    assert "limit" in response.json()["detail"]


def test_no_log_lines_is_specific(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/logs.txt": _text_route("   \n\n   \n")})
    response = client.post(
        "/api/v1/web/preview", json={"url": PUBLIC_URL}, headers=auth_headers["analyst"]
    )
    assert response.status_code == 422, response.text
    assert "No log lines" in response.json()["detail"]


# ------------------------------------------------------------------- role gate
def test_viewer_is_forbidden(client, auth_headers) -> None:
    preview = client.post(
        "/api/v1/web/preview", json={"url": PUBLIC_URL}, headers=auth_headers["viewer"]
    )
    ingest = client.post(
        "/api/v1/web/ingest", json={"url": PUBLIC_URL, "persist": False}, headers=auth_headers["viewer"]
    )
    assert preview.status_code == 403
    assert ingest.status_code == 403


# --------------------------------------------------------------------- ingest
def test_ingest_without_persist_returns_upload_shape(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/logs.txt": _text_route(FIXTURES.joinpath("sample.txt").read_text())})
    before = client.get("/api/v1/logs", headers=auth_headers["viewer"]).json()["total"]
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": PUBLIC_URL, "persist": False},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["persisted"] is False
    assert body["rows_total"] == 3
    assert body["rows_ok"] == 3
    assert sum(body["summary"]["categories"].values()) == 3
    assert sum(body["summary"]["severities"].values()) == 3
    assert body["summary"]["abstained"] == body["abstained"]
    assert body["incidents"] == []
    assert len(body["items"]) == 3
    assert all(item["log_id"] is None for item in body["items"])
    after = client.get("/api/v1/logs", headers=auth_headers["viewer"]).json()["total"]
    assert before == after


def test_line_without_level_is_not_assumed_to_be_info(monkeypatch, client, auth_headers) -> None:
    body = "user session opened for user alice\n"
    _install(monkeypatch, {"/plain.txt": _text_route(body)})
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": "http://93.184.216.34/plain.txt", "persist": True},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    # The line declares no level; a default must not be fabricated.
    assert response.json()["items"][0]["level"] is None


def test_info_level_caps_keyword_escalation(monkeypatch, client, auth_headers) -> None:
    # The line declares INFO explicitly; a line with no level is not assumed INFO.
    body = "INFO upstream dependency timeout while serving request\n"
    _install(monkeypatch, {"/plain.txt": _text_route(body)})
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": "http://93.184.216.34/plain.txt", "persist": False},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["level"] == "INFO"
    # INFO/NOTICE lines are informational: no keyword may make them Medium or higher.
    assert item["severity"] == "Low"


def test_apache_notice_is_routine_not_an_error(monkeypatch, client, auth_headers) -> None:
    body = "[Sun Dec 04 04:47:44 2005] [notice] workerEnv.init() ok /etc/httpd/conf/workers2.properties\n"
    _install(monkeypatch, {"/apache.log": _text_route(body)})
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": "http://93.184.216.34/apache.log", "persist": False},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["level"] == "INFO"
    assert item["category"] == "user_action"
    assert item["severity"] in {"Low", "Medium"}


def test_apache_error_state_is_a_high_api_failure(monkeypatch, client, auth_headers) -> None:
    body = "[Sun Dec 04 05:47:44 2005] [error] mod_jk child workerEnv in error state 6\n"
    _install(monkeypatch, {"/apache.log": _text_route(body)})
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": "http://93.184.216.34/apache.log", "persist": False},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["level"] == "ERROR"
    assert item["category"] == "api_failure"
    assert item["severity"] == "High"
    assert item["band"] == "high"


def test_sshd_pam_failure_is_high_confidence_login_failure(monkeypatch, client, auth_headers) -> None:
    body = (
        "Jun 14 15:16:01 combo sshd(pam_unix)[19939]: authentication failure; "
        "logname= uid=0 euid=0 tty=NODEVssh ruser= rhost=218.188.2.4\n"
    )
    _install(monkeypatch, {"/sshd.log": _text_route(body)})
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": "http://93.184.216.34/sshd.log", "persist": False},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["category"] == "login_failure"
    assert item["confidence"] >= 85.0
    assert item["band"] == "high"


def _sshd_burst(minute_start: int, count: int) -> str:
    return "\n".join(
        f"Jun 14 15:{minute_start + i:02d}:01 combo sshd(pam_unix)[{20000 + i}]: "
        f"authentication failure; logname= uid=0 euid=0 tty=NODEVssh ruser= rhost=10.0.0.{i + 1} user=root"
        for i in range(count)
    )


def test_ingest_returns_and_stamps_one_batch_id(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/logs.txt": _text_route(FIXTURES.joinpath("sample.txt").read_text())})
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": PUBLIC_URL, "persist": True},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body["batch_id"], int)
    results = client.get(
        f"/api/v1/uploads/{body['batch_id']}/results", headers=auth_headers["viewer"]
    )
    assert results.status_code == 200
    assert results.json()["total"] == body["rows_ok"]


def test_reimporting_the_same_page_returns_the_existing_result(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/logs.txt": _text_route(FIXTURES.joinpath("sample.txt").read_text())})
    first = client.post(
        "/api/v1/web/ingest", json={"url": PUBLIC_URL, "persist": True}, headers=auth_headers["analyst"]
    ).json()
    before = client.get("/api/v1/logs", headers=auth_headers["viewer"]).json()["total"]
    second = client.post(
        "/api/v1/web/ingest", json={"url": PUBLIC_URL, "persist": True}, headers=auth_headers["analyst"]
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["batch_id"] == first["batch_id"]
    assert body["rows_ok"] == first["rows_ok"]
    assert body["summary"]["categories"] == first["summary"]["categories"]
    after = client.get("/api/v1/logs", headers=auth_headers["viewer"]).json()["total"]
    assert after == before


def test_incident_uses_line_timestamps_and_repeat_bursts_merge(monkeypatch, client, auth_headers) -> None:
    _install(
        monkeypatch,
        {
            "/burst-a.log": _text_route(_sshd_burst(16, 5) + "\n"),
            "/burst-b.log": _text_route(_sshd_burst(21, 5) + "\n"),
        },
    )
    for path in ("/burst-a.log", "/burst-b.log"):
        response = client.post(
            "/api/v1/web/ingest",
            json={"url": f"http://93.184.216.34{path}", "persist": True},
            headers=auth_headers["analyst"],
        )
        assert response.status_code == 200, response.text

    incidents = client.get(
        "/api/v1/incidents", params={"size": 50}, headers=auth_headers["viewer"]
    ).json()["items"]
    login = [item for item in incidents if item["category"] == "login_failure"]
    assert len(login) == 1, login
    assert login[0]["log_count"] == 10
    # The window comes from the syslog lines (Jun 14), not from ingestion time.
    assert login[0]["window_start"].startswith("2026-06-14T15:16:01")
    assert login[0]["window_end"].startswith("2026-06-14T15:25:01")


def test_historical_import_counts_on_dashboard_and_keeps_event_time(
    monkeypatch, client, auth_headers
) -> None:
    """The dashboard window follows classification time, not the parsed log date.

    Imported lines keep their real timestamps (so incident windows stay June),
    but the dashboard must show the work the import just did in the 1h window.
    """
    _install(monkeypatch, {"/old-burst.log": _text_route(_sshd_burst(16, 5) + "\n")})
    url = "http://93.184.216.34/old-burst.log"
    before = client.get(
        "/api/v1/analytics/overview", params={"hours": 1}, headers=auth_headers["viewer"]
    ).json()

    response = client.post(
        "/api/v1/web/ingest",
        json={"url": url, "persist": True},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["persisted"] is True
    assert len(body["incidents"]) == 1

    incident = client.get(
        f"/api/v1/incidents/{body['incidents'][0]['id']}", headers=auth_headers["viewer"]
    ).json()
    assert incident["origin"] == "web-import"
    # Event time is preserved from the line, not replaced with the import time.
    assert incident["window_start"].startswith("2026-06-14T15:16:01")

    after = client.get(
        "/api/v1/analytics/overview", params={"hours": 1}, headers=auth_headers["viewer"]
    ).json()
    assert after["logs_in_window"] == before["logs_in_window"] + 5
    assert after["total_logs"] == before["total_logs"] + 5

    categories = client.get(
        "/api/v1/analytics/categories", params={"hours": 1}, headers=auth_headers["viewer"]
    ).json()["items"]
    login = next(item for item in categories if item["category"] == "login_failure")
    assert login["count"] == 5

    points = client.get(
        "/api/v1/analytics/timeseries", params={"hours": 1}, headers=auth_headers["viewer"]
    ).json()["points"]
    assert sum(point["count"] for point in points) == after["logs_in_window"]

    latest = client.get(
        "/api/v1/logs", params={"size": 5}, headers=auth_headers["viewer"]
    ).json()["items"]
    assert latest[0]["ts"].startswith("2026-06-14T15:")


def test_ingest_with_persist_writes_web_sourced_logs(monkeypatch, client, auth_headers) -> None:
    _install(monkeypatch, {"/logs.txt": _text_route(FIXTURES.joinpath("sample.txt").read_text())})
    before = client.get("/api/v1/logs", headers=auth_headers["viewer"]).json()["total"]
    response = client.post(
        "/api/v1/web/ingest",
        json={"url": PUBLIC_URL, "persist": True},
        headers=auth_headers["analyst"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["persisted"] is True
    assert body["rows_ok"] == 3
    assert all(item["log_id"] is not None for item in body["items"])

    logs = client.get("/api/v1/logs", params={"size": 50}, headers=auth_headers["viewer"]).json()
    assert logs["total"] == before + 3
    web_rows = [item for item in logs["items"] if item["source"] == "web_import"]
    assert len(web_rows) == 3
    # The service is the program in the line, else the system name (the URL's
    # file stem), never the ingest route label.
    assert all(item["service"] == "logs" for item in web_rows)
    assert all(item["service"] != "web-import" for item in web_rows)
