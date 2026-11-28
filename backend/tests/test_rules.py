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
