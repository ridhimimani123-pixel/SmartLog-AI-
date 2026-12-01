from __future__ import annotations

from app.ml.severity import derive_severity


def test_info_line_cannot_escalate_to_high() -> None:
    severity, unconfirmed = derive_severity(
        "INFO", "api_failure", "upstream dependency timeout while serving request"
    )
    # An INFO line is never Medium, High or Critical, whatever its category says.
    assert severity == "Low"
    assert unconfirmed is False


def test_debug_line_is_never_medium_or_higher() -> None:
    severity, _ = derive_severity("DEBUG", "security_alert", "breach detected")
    assert severity == "Low"


def test_warn_line_cannot_become_critical() -> None:
    severity, _ = derive_severity(
        "WARN", "security_alert", "possible breach detected in request payload"
    )
    assert severity == "High"


def test_error_line_keeps_its_category_floor() -> None:
    severity, _ = derive_severity("ERROR", "database_error", "deadlock detected")
    assert severity == "High"


def test_critical_line_stays_critical() -> None:
    severity, _ = derive_severity("CRITICAL", "payment_issue", "gateway down")
    assert severity == "Critical"
