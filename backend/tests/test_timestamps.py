from __future__ import annotations

from datetime import datetime

from app.ml.timestamps import parse_log_timestamp

NOW = datetime(2026, 11, 30, 12, 0, 0)


def test_syslog_timestamp_uses_the_current_year() -> None:
    parsed = parse_log_timestamp(
        "Jun 29 12:12:03 combo sshd(pam_unix)[19939]: authentication failure", now=NOW
    )
    assert parsed == datetime(2026, 6, 29, 12, 12, 3)


def test_syslog_timestamp_in_the_future_rolls_back_a_year() -> None:
    parsed = parse_log_timestamp("Dec 31 23:59:59 host kernel: ok", now=NOW)
    assert parsed == datetime(2025, 12, 31, 23, 59, 59)


def test_apache_timestamp_has_an_explicit_year() -> None:
    parsed = parse_log_timestamp(
        "[Sun Dec 04 04:47:44 2005] [notice] workerEnv.init() ok", now=NOW
    )
    assert parsed == datetime(2005, 12, 4, 4, 47, 44)


def test_iso_timestamp_with_z_suffix() -> None:
    parsed = parse_log_timestamp("2026-11-27T10:00:04Z ERROR boom", now=NOW)
    assert parsed == datetime(2026, 11, 27, 10, 0, 4)


def test_iso_timestamp_with_offset_is_converted_to_utc() -> None:
    parsed = parse_log_timestamp("2026-11-27T12:00:04+02:00 ERROR boom", now=NOW)
    assert parsed == datetime(2026, 11, 27, 10, 0, 4)


def test_iso_timestamp_with_comma_millis_and_space() -> None:
    parsed = parse_log_timestamp("2026-11-27 10:00:04,250 WARN slow", now=NOW)
    assert parsed == datetime(2026, 11, 27, 10, 0, 4, 250000)


def test_line_without_a_timestamp_falls_back_to_none() -> None:
    assert parse_log_timestamp("upstream returned HTTP 503", now=NOW) is None


def test_invalid_calendar_date_is_ignored() -> None:
    assert parse_log_timestamp("2026-02-30T10:00:00Z boom", now=NOW) is None
