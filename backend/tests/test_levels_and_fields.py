"""Stage 4: level extraction, fallback categories and provenance fields.

Every input here is a small inline string; no dataset file is read.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from app.ml.levels import extract_level
from app.ml.pipeline import HybridPipeline
from app.ml.timestamps import parse_log_timestamp
from app.services.fields import extract_service, system_name_from_filename, system_name_from_url

NOW = datetime(2026, 11, 30, 12, 0, 0)


# --------------------------------------------------------------------- levels
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-01-02 03:04:05 ERROR connection refused", "ERROR"),
        ("err: could not bind socket", "ERROR"),
        ("[Sun Dec 04 04:47:44 2005] [error] worker failed", "ERROR"),
        ("warning: queue depth high", "WARN"),
        ("WARN slow query", "WARN"),
        ("[notice] workerEnv.init() ok", "INFO"),
        ("INFO started", "INFO"),
        ("debug: cache warm", "DEBUG"),
        ("critical: disk controller offline", "CRITICAL"),
        ("crit: disk controller offline", "CRITICAL"),
        ("fatal: panic in scheduler", "CRITICAL"),
        ("alert: rotation failed", "CRITICAL"),
        ("emerg: power loss", "CRITICAL"),
        ("<3> interface down", "ERROR"),
        ("<7> daemon starting", "DEBUG"),
        ("<5> session opened", "INFO"),
        ("[E] failed to open file", "ERROR"),
        ("level=W request rejected", "WARN"),
        ("I: service ready", "INFO"),
        ("E 10:00:00 startup failed", "ERROR"),
    ],
)
def test_levels_are_normalised(text: str, expected: str) -> None:
    assert extract_level(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "user session opened for user alice",
        "upstream returned an unexpected payload",
        "2026-01-02 03:04:05 request completed",
        "",
    ],
)
def test_a_line_without_a_level_returns_none(text: str) -> None:
    assert extract_level(text) is None


# ---------------------------------------------------------------- timestamps
def test_hdfs_timestamp_is_parsed() -> None:
    parsed = parse_log_timestamp("081109 203615 148 INFO dfs.DataNode$PacketResponder: ok", now=NOW)
    assert parsed == datetime(2008, 11, 9, 20, 36, 15)


def test_openstack_timestamp_with_millis_and_space_is_parsed() -> None:
    parsed = parse_log_timestamp("2017-05-16 00:00:01.000 1 INFO nova.wsgi.server started", now=NOW)
    assert parsed == datetime(2017, 5, 16, 0, 0, 1, 0)


def test_invalid_hdfs_date_does_not_crash() -> None:
    assert parse_log_timestamp("081332 203615 148 INFO bad day", now=NOW) is None


# ---------------------------------------------------------- pipeline fallback
def test_info_without_a_rule_is_normal_and_low(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("routine housekeeping finished", level="INFO")
    assert result.category == "Normal"
    assert result.severity == "Low"
    assert result.stage_used == "level"
    assert result.abstained is False


def test_debug_without_a_rule_is_normal(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("trace point reached", level="DEBUG")
    assert result.category == "Normal"
    assert result.severity == "Low"


@pytest.mark.parametrize(
    ("level", "category", "severity"),
    [
        ("WARN", "Warning", "Medium"),
        ("ERROR", "Error", "High"),
        ("CRITICAL", "Critical Failure", "High/Critical"),
    ],
)
def test_level_fallback_categories(
    tiny_pipeline: HybridPipeline, level: str, category: str, severity: str
) -> None:
    result = tiny_pipeline.classify("unrecognised subsystem message", level=level)
    assert result.category == category
    allowed = set(severity.split("/"))
    assert result.severity in allowed
    assert result.stage_used == "level"


def test_unknown_anomaly_requires_no_level_and_no_rule(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("unrecognised subsystem message")
    assert result.category == "unknown_anomaly"
    assert result.abstained is True

    rule_hit = tiny_pipeline.classify("deadlock detected while updating invoices")
    assert rule_hit.category == "database_error"
    assert rule_hit.abstained is False


def test_info_line_is_never_medium_or_higher_even_when_a_rule_fires(
    tiny_pipeline: HybridPipeline,
) -> None:
    # ``res-disk`` is a High rule; the declared INFO level still caps severity.
    result = tiny_pipeline.classify("disk usage is at 99% on /var", level="INFO")
    assert result.severity in {"Low"}
    assert result.severity not in {"Medium", "High", "Critical"}


def test_level_only_confidence_is_lower_than_a_rule_match(tiny_pipeline: HybridPipeline) -> None:
    fallback = tiny_pipeline.classify("routine housekeeping finished", level="INFO")
    rule_match = tiny_pipeline.classify("deadlock detected while updating invoices")
    assert fallback.category == "Normal"
    assert fallback.confidence < rule_match.confidence
    assert fallback.confidence < 70.0


# ------------------------------------------------------------------- fields
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Jun 14 15:16:01 combo sshd(pam_unix)[19939]: authentication failure; "
            "logname= uid=0",
            "sshd",
        ),
        ("Jun 14 15:16:01 combo ftpd[123]: connection closed", "ftpd"),
        ("app-api: request handled", "app-api"),
        ("kernel: audit record", "kernel"),
        ("2026-01-02T03:04:05Z ERROR payment gateway timeout", None),
        ("plain message without a program", None),
    ],
)
def test_service_is_the_program_name(text: str, expected: str | None) -> None:
    assert extract_service(text) == expected


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("Linux_2k.log", "Linux_2k"),
        ("report (4).txt", "report"),
        ("/tmp/nested/Apache_2k.log", "Apache_2k"),
    ],
)
def test_system_name_from_filename(filename: str, expected: str) -> None:
    assert system_name_from_filename(filename) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://93.184.216.34/logs/Linux_2k.log", "Linux_2k"),
        ("https://example.com/OpenStack_2k.txt?raw=1", "OpenStack_2k"),
        ("https://example.com/", "example.com"),
    ],
)
def test_system_name_from_url(url: str, expected: str) -> None:
    assert system_name_from_url(url) == expected
