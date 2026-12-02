"""Stage 1: a curated, versioned pack of high-precision regex rules.

Design rules:
* One line of log text -> at most one winning rule (the first match in curated
  order), so "which regex fired" is always a single, explainable answer.
* Only patterns that are genuinely diagnostic of a category live here. A miss is
  not a failure: Stage 2 handles everything the pack does not recognise.
* Every rule carries a specificity so the decision table can let a high
  specificity rule override a weakly-confident model.
  57 predefined rules
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from app.core.constants import ALL_CATEGORIES

__all__ = ["Rule", "RuleMatch", "RULES", "RULES_VERSION", "match_rule"]

RULES_VERSION: Final[str] = "2026.11.2"


@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    pattern: re.Pattern[str]
    severity: str
    specificity: str  # "high" | "medium"
    description: str

    def fired(self, text: str) -> bool:
        return self.pattern.search(text) is not None


@dataclass(frozen=True)
class RuleMatch:
    rule_id: str
    category: str
    severity: str
    specificity: str
    description: str
    matched_text: str


def _rule(
    rid: str,
    category: str,
    pattern: str,
    severity: str,
    specificity: str,
    description: str,
    *,
    flags: int = re.IGNORECASE,
) -> Rule:
    assert category in ALL_CATEGORIES, category
    return Rule(
        id=rid,
        category=category,
        pattern=re.compile(pattern, flags),
        severity=severity,
        specificity=specificity,
        description=description,
    )


# Ordered by specificity: the first match wins.
RULES: Final[tuple[Rule, ...]] = (
    # ---------------------------------------------------------------- security
    _rule(
        "sec-brute-force",
        "security_alert",
        r"(brute[- ]force|credential stuffing|repeated failed login attempts from|"
        r"too many failed attempts from single (?:ip|host))",
        "Critical",
        "high",
        "Brute-force / credential-stuffing signature",
    ),
    _rule(
        "sec-injection",
        "security_alert",
        r"(sql injection|union select|script injection|xss payload|"
        r"command injection attempt|path traversal attempt)",
        "Critical",
        "high",
        "Injection attempt in request payload",
    ),
    _rule(
        "sec-privilege",
        "security_alert",
        r"(privilege escalation|elevation of privilege|unauthorized access attempt|"
        r"access denied for admin endpoint|permission boundary violation)",
        "Critical",
        "high",
        "Privilege boundary violation",
    ),
    _rule(
        "sec-exfil",
        "security_alert",
        r"(data exfiltration|unusual outbound transfer|bulk export of customer records|"
        r"possible data leak)",
        "Critical",
        "high",
        "Suspected data exfiltration",
    ),
    _rule(
        "sec-token-reuse",
        "security_alert",
        r"(token (?:replay|reuse) detected|revoked token presented|"
        r"signature verification failed for api key)",
        "High",
        "high",
        "Invalid / replayed credential presented",
    ),
    _rule(
        "sec-malware",
        "security_alert",
        r"(malware signature|ransomware|suspicious binary executed|"
        r"integrity check failed for system file)",
        "Critical",
        "high",
        "Host-level compromise indicator",
    ),
    # -------------------------------------------------------------- database
    _rule(
        "db-deadlock",
        "database_error",
        r"(deadlock (?:detected|found)|deadlock while|conflicting lock)",
        "High",
        "high",
        "Row/table lock deadlock",
    ),
    _rule(
        "db-ora",
        "database_error",
        r"\bora-\d{4,5}\b",
        "High",
        "high",
        "Oracle error code",
    ),
    _rule(
        "db-pool",
        "database_error",
        r"(connection pool (?:exhausted|saturated)|too many connections|"
        r"max_connections reached|could not acquire (?:a )?connection)",
        "High",
        "high",
        "Connection pool exhaustion",
    ),
    _rule(
        "db-replica-lag",
        "database_error",
        r"(replication lag|read replica behind by|binlog apply delay|"
        r"standby is not in sync)",
        "Medium",
        "high",
        "Replication lag",
    ),
    _rule(
        "db-corruption",
        "database_error",
        r"(page checksum mismatch|index corruption|data corruption detected|"
        r"table is marked as crashed)",
        "Critical",
        "high",
        "Storage-level corruption",
    ),
    _rule(
        "db-query-timeout",
        "database_error",
        r"(query (?:timed out|exceeded statement timeout)|statement timeout|"
        r"lock wait timeout exceeded)",
        "High",
        "medium",
        "Query / lock wait timeout",
    ),
    # ------------------------------------------------------------- api layer
    _rule(
        "api-upstream-5xx",
        "api_failure",
        r"(upstream (?:service )?returned (?:http )?5\d{2}|"
        r"gateway (?:timeout|error) \(50[234]\)|bad gateway|service unavailable)",
        "High",
        "high",
        "Upstream 5xx response",
    ),
    _rule(
        "api-connection-refused",
        "api_failure",
        r"(connection refused|econnrefused|econnreset|socket hang up|"
        r"tls handshake failed)",
        "High",
        "high",
        "Transport-level failure to a dependency",
    ),
    _rule(
        "api-circus",
        "api_failure",
        r"(circuit breaker (?:opened|tripped)|fallback triggered|"
        r"retry budget exhausted)",
        "High",
        "high",
        "Resilience pattern engaged",
    ),
    _rule(
        "api-schema",
        "api_failure",
        r"(response schema validation failed|unexpected field in payload|"
        r"contract mismatch|deserialization error)",
        "Medium",
        "high",
        "Contract/schema mismatch",
    ),
    _rule(
        "api-rate-limited",
        "api_failure",
        r"(429 too many requests|rate limit exceeded by upstream|throttled by provider)",
        "Medium",
        "medium",
        "Upstream rate limiting",
    ),
    # ------------------------------------------------------------ payment
    _rule(
        "pay-declined",
        "payment_issue",
        r"(card (?:was )?declined|payment declined|insufficient funds|"
        r"do not honor|issuer declined)",
        "High",
        "high",
        "Issuer declined the charge",
    ),
    _rule(
        "pay-gateway",
        "payment_issue",
        r"(payment gateway (?:timeout|unavailable|error)|psp (?:timeout|error)|"
        r"acquirer rejected|3ds challenge failed)",
        "High",
        "high",
        "Payment provider failure",
    ),
    _rule(
        "pay-mismatch",
        "payment_issue",
        r"(amount mismatch|settlement mismatch|captured amount differs|"
        r"double charge detected|duplicate payment)",
        "High",
        "high",
        "Amount / settlement inconsistency",
    ),
    _rule(
        "pay-refund",
        "payment_issue",
        r"(refund failed|refund could not be processed|chargeback received|"
        r"reversal rejected)",
        "Medium",
        "high",
        "Refund / chargeback problem",
    ),
    _rule(
        "pay-invoice",
        "payment_issue",
        r"(invoice total does not match line items|tax calculation rejected|"
        r"currency not supported by processor)",
        "Medium",
        "medium",
        "Invoice calculation rejected",
    ),
    # --------------------------------------------------------------- login
    _rule(
        "auth-pam-failure",
        "login_failure",
        r"authentication failure;\s*(?:logname|uid|euid|tty|ruser|rhost|user)=",
        "Medium",
        "high",
        "PAM authentication failure record",
    ),
    _rule(
        "auth-pam-unknown-user",
        "login_failure",
        r"check pass; user unknown",
        "Medium",
        "high",
        "PAM check-pass for an unknown user",
    ),
    _rule(
        "auth-invalid-credentials",
        "login_failure",
        r"(invalid credentials|incorrect password|authentication failed for|"
        r"unknown username|password mismatch)",
        "Medium",
        "high",
        "Rejected credentials",
    ),
    _rule(
        "auth-mfa",
        "login_failure",
        r"(mfa (?:code )?(?:invalid|expired)|one[- ]time password (?:invalid|expired)|"
        r"totp verification failed)",
        "Medium",
        "high",
        "Second factor rejected",
    ),
    _rule(
        "auth-session",
        "login_failure",
        r"(session (?:expired|invalidated)|refresh token (?:expired|revoked)|"
        r"sso assertion (?:expired|invalid))",
        "Medium",
        "high",
        "Session / token no longer valid",
    ),
    _rule(
        "auth-locked",
        "login_failure",
        r"(account (?:is )?locked|user disabled|cannot sign in|login blocked by policy)",
        "Medium",
        "medium",
        "Account cannot authenticate",
    ),
    # ---------------------------------------------------------- resource usage
    _rule(
        "res-disk",
        "resource_usage",
        r"(disk (?:usage|space) (?:is )?(?:at|above) \d{2}%|no space left on device|"
        r"filesystem (?:full|read-only))",
        "High",
        "high",
        "Disk exhaustion",
    ),
    _rule(
        "res-oom",
        "resource_usage",
        r"(oom[- ]?kill(?:ed)?|out of memory|memory cgroup limit|"
        r"killed process due to memory pressure)",
        "Critical",
        "high",
        "Memory exhaustion / OOM kill",
    ),
    _rule(
        "res-cpu",
        "resource_usage",
        r"(cpu (?:usage|throttl\w*) (?:at|above) \d{2}%|load average (?:is )?high|"
        r"cpu quota exceeded)",
        "Medium",
        "high",
        "CPU saturation",
    ),
    _rule(
        "res-quota",
        "resource_usage",
        r"(quota exceeded|storage limit reached|throughput limit reached|"
        r"thread pool saturated)",
        "Medium",
        "medium",
        "Quota / capacity limit",
    ),
    # ------------------------------------------------------------- workflow
    _rule(
        "wf-transition",
        "workflow_error",
        r"(illegal (?:state )?transition|workflow step failed|state machine rejected|"
        r"cannot move (?:ticket|claim|order) to)",
        "Medium",
        "high",
        "Invalid workflow transition",
    ),
    _rule(
        "wf-stuck",
        "workflow_error",
        r"(job (?:is )?stuck|batch did not progress|approval (?:timed out|not received)|"
        r"saga compensation triggered)",
        "Medium",
        "high",
        "Workflow stalled",
    ),
    _rule(
        "wf-dependency",
        "workflow_error",
        r"(prerequisite (?:step|task) not completed|missing mandatory field in case|"
        r"escalation rule could not be evaluated)",
        "Low",
        "medium",
        "Workflow dependency missing",
    ),
    # ----------------------------------------------------------- user action
    _rule(
        "ua-view",
        "user_action",
        r"(user (?:viewed|opened|downloaded|exported|printed) (?:the )?(?:report|dashboard|record|invoice|payslip))",
        "Low",
        "high",
        "User read/export action",
    ),
    _rule(
        "ua-update",
        "user_action",
        r"(user (?:updated|changed|edited) (?:their )?(?:profile|address|preferences|notification settings)|"
        r"password (?:was )?changed by user|consent (?:granted|withdrawn))",
        "Low",
        "high",
        "User self-service change",
    ),
    _rule(
        "ua-create",
        "user_action",
        r"(user (?:created|added|invited) (?:a )?(?:new )?(?:contact|ticket|lead|employee|campaign)|"
        r"account created for)",
        "Low",
        "medium",
        "User create action",
    ),
    # ------------------------------------------------ Linux host / Apache ops
    # Ordered first-match-wins: failures before the routine lines they resemble.
    _rule(
        "os-kernel-panic",
        "resource_usage",
        r"\bkernel:\s*.*\b(?:oops|panic|bug:|segfault)\b|kernel panic",
        "Critical",
        "high",
        "Kernel panic / oops",
    ),
    _rule(
        "os-logrotate-failure",
        "workflow_error",
        r"logrotate:\s*ALERT exited abnormally",
        "Medium",
        "high",
        "Maintenance job (logrotate) failed",
    ),
    _rule(
        "os-ftpd-failure",
        "login_failure",
        r"\b(?:ftpd|vsftpd|proftpd|pure-ftpd)(?:\[\d+\])?:.*"
        r"(?:failed|denied|refused|authentication failure)",
        "Medium",
        "high",
        "FTP authentication failure",
    ),
    _rule(
        "apache-jk-error",
        "api_failure",
        r"(?:mod_jk|jk2)\b.*(?:in error state|error state \d)",
        "High",
        "high",
        "mod_jk worker in error state",
    ),
    _rule(
        "apache-dir-forbidden",
        "security_alert",
        r"Directory index forbidden by rule",
        "Medium",
        "high",
        "Directory listing denied by policy",
    ),
    _rule(
        "apache-error",
        "api_failure",
        r"\[error\]\s",
        "High",
        "high",
        "Apache error-level entry",
    ),
    _rule(
        "apache-warn",
        "api_failure",
        r"\[warn(?:ing)?\]\s",
        "Medium",
        "medium",
        "Apache warning-level entry",
    ),
    _rule(
        "apache-notice",
        "user_action",
        r"\[notice\]\s",
        "Low",
        "high",
        "Apache notice-level entry (routine)",
    ),
    _rule(
        "apache-info",
        "user_action",
        r"\[info\]\s",
        "Low",
        "high",
        "Apache info-level entry (routine)",
    ),
    _rule(
        "os-sshd-session",
        "user_action",
        r"sshd(?:\(\w+\))?(?:\[\d+\])?:\s*(?:session (?:opened|closed)|"
        r"pam_unix.*session (?:opened|closed))",
        "Low",
        "high",
        "sshd session lifecycle",
    ),
    _rule(
        "os-su-session",
        "user_action",
        r"\bsu(?:\(\w+\))?(?:\[\d+\])?:\s*(?:session (?:opened|closed)|pam_unix.*session)",
        "Low",
        "high",
        "su session lifecycle",
    ),
    _rule(
        "os-ftpd",
        "user_action",
        r"\b(?:ftpd|vsftpd|proftpd|pure-ftpd)(?:\[\d+\])?:\s",
        "Low",
        "high",
        "FTP session activity",
    ),
    _rule(
        "os-xinetd",
        "user_action",
        r"\bxinetd(?:\[\d+\])?:\s",
        "Low",
        "medium",
        "xinetd service activity",
    ),
    _rule(
        "os-logrotate",
        "user_action",
        r"\blogrotate\b",
        "Low",
        "medium",
        "Routine log rotation",
    ),
    _rule(
        "os-cups",
        "user_action",
        r"\b(?:cups|cupsd)(?:\[\d+\])?:\s",
        "Low",
        "medium",
        "Print service activity",
    ),
    _rule(
        "os-cron",
        "user_action",
        r"\bcron(?:d)?(?:\[\d+\])?:\s",
        "Low",
        "medium",
        "Scheduled job activity",
    ),
    _rule(
        "os-sudo",
        "user_action",
        r"\bsudo(?:\[\d+\])?:\s",
        "Low",
        "medium",
        "Privileged command activity",
    ),
    _rule(
        "os-kernel",
        "user_action",
        r"\bkernel:\s",
        "Low",
        "medium",
        "Routine kernel message",
    ),
    _rule(
        "apache-jk-init",
        "user_action",
        r"(?:jk2_init\(\)|workerEnv\.init\(\))",
        "Low",
        "high",
        "mod_jk worker startup (routine)",
    ),
)


def match_rule(text: str) -> RuleMatch | None:
    """Return the first (most specific) rule that fires on ``text``."""
    for rule in RULES:
        m = rule.pattern.search(text)
        if m is not None:
            return RuleMatch(
                rule_id=rule.id,
                category=rule.category,
                severity=rule.severity,
                specificity=rule.specificity,
                description=rule.description,
                matched_text=m.group(0),
            )
    return None
