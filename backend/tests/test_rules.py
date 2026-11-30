from __future__ import annotations

import pytest

from app.core.constants import TRAINABLE_CATEGORIES
from app.ml.rules import RULES, RULES_VERSION, match_rule


def test_rule_ids_are_unique() -> None:
    ids = [rule.id for rule in RULES]
    assert len(ids) == len(set(ids))


def test_every_trainable_category_has_a_rule() -> None:
    covered = {rule.category for rule in RULES}
    assert set(TRAINABLE_CATEGORIES) <= covered


def test_representative_matches() -> None:
    cases = {
        "deadlock detected while updating invoice rows": "db-deadlock",
        "upstream service returned HTTP 503": "api-upstream-5xx",
        "card was declined by the issuer": "pay-declined",
        "invalid credentials supplied for account": "auth-invalid-credentials",
        "brute force detected from single host": "sec-brute-force",
        "no space left on device": "res-disk",
        "illegal state transition on ticket": "wf-transition",
        "user viewed the invoice report": "ua-view",
    }
    for text, expected in cases.items():
        match = match_rule(text)
        assert match is not None, text
        assert match.rule_id == expected, (text, match.rule_id)


def test_neutral_text_does_not_match() -> None:
    assert match_rule("quarterly planning meeting moved to thursday") is None


def test_match_reports_category_and_specificity() -> None:
    match = match_rule("ORA-01555 snapshot too old")
    assert match is not None
    assert match.category == "database_error"
    assert match.specificity == "high"
    assert match.matched_text


def test_pam_failure_rule_matches_auth_failure_records() -> None:
    match = match_rule(
        "Nov 27 10:00:01 host sshd[1234]: authentication failure; "
        "logname= uid=0 euid=0 tty=ssh ruser= rhost=10.0.0.9 user=root"
    )
    assert match is not None
    assert match.rule_id == "auth-pam-failure"
    assert match.category == "login_failure"
    assert match.severity == "Medium"
    assert match.specificity == "high"


def test_pam_unknown_user_rule_matches_check_pass_line() -> None:
    match = match_rule("Nov 27 10:00:02 host sshd[1234]: check pass; user unknown")
    assert match is not None
    assert match.rule_id == "auth-pam-unknown-user"
    assert match.category == "login_failure"
    assert match.severity == "Medium"


@pytest.mark.parametrize(
    "text",
    [
        "authentication failure; retrying in 5 seconds",
        "check pass; user found",
        "authentication failure for account alice",
    ],
)
def test_pam_rules_do_not_match_near_miss_lines(text: str) -> None:
    match = match_rule(text)
    assert match is None or match.rule_id not in {"auth-pam-failure", "auth-pam-unknown-user"}


def test_rules_version_is_pinned() -> None:
    assert RULES_VERSION == "2026.11.2"


@pytest.mark.parametrize(
    ("text", "expected", "category", "severity"),
    [
        (
            "[Sun Dec 04 04:47:44 2005] [notice] jk2_init() Found child 123 in scoreboard slot 4",
            "apache-notice",
            "user_action",
            "Low",
        ),
        (
            "[Sun Dec 04 04:47:44 2005] [notice] workerEnv.init() ok /etc/httpd/conf/workers2.properties",
            "apache-notice",
            "user_action",
            "Low",
        ),
        (
            "[Sun Dec 04 05:47:44 2005] [error] mod_jk child workerEnv in error state 6",
            "apache-jk-error",
            "api_failure",
            "High",
        ),
        (
            "[Sun Dec 04 05:48:44 2005] [error] [client 10.0.0.1] Directory index forbidden by rule: /var/www/html/",
            "apache-dir-forbidden",
            "security_alert",
            "Medium",
        ),
        (
            "Jun 14 15:16:03 combo su(pam_unix)[23]: session opened for user cyrus by (uid=0)",
            "os-su-session",
            "user_action",
            "Low",
        ),
        (
            "Jun 14 15:16:03 combo sshd(pam_unix)[24]: session opened for user root by (uid=0)",
            "os-sshd-session",
            "user_action",
            "Low",
        ),
        (
            "Jun 14 15:16:05 combo ftpd[15919]: connection from 210.223.97.117",
            "os-ftpd",
            "user_action",
            "Low",
        ),
        (
            "Jun 15 04:06:20 combo logrotate: ALERT exited abnormally with [1]",
            "os-logrotate-failure",
            "workflow_error",
            "Medium",
        ),
        (
            "Jun 15 04:07:20 combo kernel: Kernel panic - not syncing: Fatal exception",
            "os-kernel-panic",
            "resource_usage",
            "Critical",
        ),
        (
            "Jun 15 04:08:20 combo xinetd[123]: START: sgi_fam pid=456",
            "os-xinetd",
            "user_action",
            "Low",
        ),
        (
            "Jun 15 04:09:20 combo cupsd[789]: Listening to 0.0.0.0 on port 631",
            "os-cups",
            "user_action",
            "Low",
        ),
    ],
)
def test_linux_and_apache_rules(text: str, expected: str, category: str, severity: str) -> None:
    match = match_rule(text)
    assert match is not None, text
    assert match.rule_id == expected, (text, match.rule_id)
    assert match.category == category
    assert match.severity == severity
    assert match.specificity == "high" or expected in {"os-xinetd", "os-cups"}
