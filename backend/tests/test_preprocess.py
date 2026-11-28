from __future__ import annotations

import pytest

from app.ml.preprocess import normalize_text, preprocess


def test_masks_timestamp_ip_and_numbers() -> None:
    processed = preprocess(
        "2026-11-04T12:00:00Z ERROR connection from 10.0.0.4:5432 failed after 3 retries"
    )
    assert "__ts__" in processed.normalized
    assert "__ip__" in processed.normalized
    assert "__num__" in processed.normalized
    assert "10.0.0.4" not in processed.normalized
    assert "2026-11-04" not in processed.normalized


def test_masks_uuid_url_email_and_id() -> None:
    processed = preprocess(
        "user jane.doe@example.com hit https://api.example.com/v1 "
        "with request-id=abc123 token 550e8400-e29b-41d4-a716-446655440000"
    )
    assert "__email__" in processed.normalized
    assert "__url__" in processed.normalized
    assert "__uuid__" in processed.normalized
    assert "jane.doe" not in processed.normalized


def test_strips_leading_level_tag() -> None:
    for raw in ("[ERROR] payment gateway timeout", "WARN - disk usage high", "CRITICAL: breach"):
        normalized = normalize_text(raw)
        assert not normalized.startswith(("error", "warn", "critical"))


def test_level_word_inside_text_is_kept() -> None:
    # Only a *leading* level tag is stripped; the word can matter elsewhere.
    assert "error" in normalize_text("parser returned error for payload")


def test_tokens_and_display() -> None:
    processed = preprocess("2026-11-04T12:00:00Z checkout failed for 10.0.0.4")
    assert "checkout" in processed.tokens
    assert "__ts__" not in processed.display
    assert "<TIMESTAMP>" in processed.display
    assert "<IP>" in processed.display


def test_masked_values_are_preserved() -> None:
    processed = preprocess("request from 172.16.0.9 failed")
    assert "172.16.0.9" in processed.masked["ip"]


def test_empty_and_whitespace() -> None:
    processed = preprocess("   ")
    assert processed.normalized == ""
    assert processed.tokens == ()


def test_non_string_rejected() -> None:
    with pytest.raises(TypeError):
        preprocess(123)  # type: ignore[arg-type]
