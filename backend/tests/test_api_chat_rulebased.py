from __future__ import annotations

import pytest

from tests.test_api_incidents import _upload_logs


def _ask(client, auth_headers, message):
    return client.post(
        "/api/v1/chat",
        json={"message": message},
        headers=auth_headers["analyst"],
    )


def test_chat_rule_based_no_match(client, auth_headers) -> None:
    response = _ask(client, auth_headers, "zzzzqx no such thing")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "rule_based"
    assert "I couldn't find that in the stored incidents" in body["answer"]
    assert body["citations"] == []


def test_chat_rule_based_open_incidents(client, auth_headers) -> None:
    _upload_logs(client, auth_headers, num_lines=8)
    response = _ask(client, auth_headers, "Which incidents are open?")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "rule_based"
    assert body["citations"]
    assert "INC-" in body["answer"]
    assert "open" in body["answer"].lower() or "Found" in body["answer"]


def test_chat_rule_based_counts_and_timestamps(client, auth_headers) -> None:
    _upload_logs(client, auth_headers, num_lines=8)
    response = _ask(client, auth_headers, "How many incidents are there?")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["citations"]
    assert "created=" in body["answer"]
    assert "logs=" in body["answer"]


def test_chat_rule_based_why_keyword(client, auth_headers) -> None:
    _upload_logs(client, auth_headers, num_lines=8)
    response = _ask(client, auth_headers, "Why did payment fail?")
    assert response.status_code == 200, response.text
    body = response.json()
    # Either matches incidents or honestly reports none.
    assert body["provider"] == "rule_based"
    assert body["answer"]
