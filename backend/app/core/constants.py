"""Domain constants shared by the ML pipeline, the API and the tests.

Single source of truth: the generator, trainer, evaluator and serving pipeline
all import from here, so a label typo can never silently split a class in two.
"""

from __future__ import annotations

from typing import Final, Literal

Category = Literal[
    "database_error",
    "api_failure",
    "login_failure",
    "payment_issue",
    "security_alert",
    "resource_usage",
    "workflow_error",
    "user_action",
    "unknown_anomaly",
]

#: The 8 categories the classifier is trained on.
TRAINABLE_CATEGORIES: Final[tuple[str, ...]] = (
    "database_error",
    "api_failure",
    "login_failure",
    "payment_issue",
    "security_alert",
    "resource_usage",
    "workflow_error",
    "user_action",
)

#: Output-only label used when the pipeline abstains. Never appears in training.
UNKNOWN_CATEGORY: Final[str] = "unknown_anomaly"

#: Every label the UI can ever render.
ALL_CATEGORIES: Final[tuple[str, ...]] = TRAINABLE_CATEGORIES + (UNKNOWN_CATEGORY,)

#: Human-readable category labels. Acronyms such as API stay uppercase, which a plain
#: ``str.title()`` would render as "Api Failure".
CATEGORY_LABELS: Final[dict[str, str]] = {
    "database_error": "Database Error",
    "api_failure": "API Failure",
    "login_failure": "Login Failure",
    "payment_issue": "Payment Issue",
    "security_alert": "Security Alert",
    "resource_usage": "Resource Usage",
    "workflow_error": "Workflow Error",
    "user_action": "User Action",
    UNKNOWN_CATEGORY: "Unknown Anomaly",
}


def category_label(category: str) -> str:
    """Return the display label for a category, keeping known acronyms uppercase."""
    return CATEGORY_LABELS.get(category, category.replace("_", " ").title())

SEVERITIES: Final[tuple[str, ...]] = ("Low", "Medium", "High", "Critical")
SEVERITY_RANK: Final[dict[str, int]] = {s: i for i, s in enumerate(SEVERITIES)}

LEVELS: Final[tuple[str, ...]] = ("DEBUG", "INFO", "WARN", "ERROR", "CRITICAL")
LEVEL_SEVERITY: Final[dict[str, str]] = {
    "DEBUG": "Low",
    "INFO": "Low",
    "WARN": "Medium",
    "ERROR": "High",
    "CRITICAL": "Critical",
}

#: Category used when no regex rule matched but the line declared a level. These
#: are generic buckets, never dataset-specific phrases, and ``unknown_anomaly``
#: is reserved for lines with neither a rule nor a level.
NORMAL_CATEGORY: Final[str] = "Normal"
WARNING_CATEGORY: Final[str] = "Warning"
ERROR_CATEGORY: Final[str] = "Error"
CRITICAL_CATEGORY: Final[str] = "Critical Failure"
LEVEL_FALLBACK_CATEGORY: Final[dict[str, str]] = {
    "DEBUG": NORMAL_CATEGORY,
    "INFO": NORMAL_CATEGORY,
    "WARN": WARNING_CATEGORY,
    "ERROR": ERROR_CATEGORY,
    "CRITICAL": CRITICAL_CATEGORY,
}

BANDS: Final[tuple[str, ...]] = ("high", "medium", "low")
BAND_HIGH_MIN: Final[float] = 85.0
BAND_MEDIUM_MIN: Final[float] = 60.0

#: Confidence blend weights and exponents (documented in docs/01-ARCHITECTURE.md).
CONFIDENCE_WEIGHTS: Final[dict[str, float]] = {
    "probability": 0.55,
    "margin": 0.20,
    "entropy": 0.15,
    "ood": 0.10,
}

#: Abstain policy (revised after the first evaluation, see the design revision log).
#: OOD is a soft signal: it only vetoes predictions the model is not already
#: confident about. In-distribution logs are always decided by probability alone.
OOD_ABSTAIN_RISK: Final[float] = 0.75
ABSTAIN_PROBABILITY: Final[float] = 0.35
OOD_ABSTAIN_PROBABILITY: Final[float] = 0.60

#: How sure the model must be for its category to outrank the line's own level.
#: Above :data:`ABSTAIN_PROBABILITY` but below this, a declared level still
#: decides the bucket, because a weak model guess is not an answer.
MODEL_DECISION_PROBABILITY: Final[float] = 0.65

#: Stage 4 can never be auto-handled.
LLM_MAX_BAND: Final[str] = "medium"

#: Novelty-sensitivity presets: how strict the OOD veto is. Only the risk
#: threshold changes; the probability floor (ABSTAIN_PROBABILITY) and the OOD
#: probability cap (OOD_ABSTAIN_PROBABILITY) stay fixed. Evaluation reports the
#: trade-off curve for these levels, and the Settings page can offer them later.
NOVELTY_SENSITIVITY_LEVELS: Final[tuple[dict[str, float | str | bool], ...]] = (
    {"id": "lenient", "label": "Lenient", "risk_threshold": 0.90, "default": False},
    {"id": "relaxed", "label": "Relaxed", "risk_threshold": 0.80, "default": False},
    {"id": "balanced", "label": "Balanced (default)", "risk_threshold": 0.75, "default": True},
    {"id": "strict", "label": "Strict", "risk_threshold": 0.65, "default": False},
    {"id": "very_strict", "label": "Very strict", "risk_threshold": 0.55, "default": False},
)

#: Severity floor implied by a category, before escalation.
CATEGORY_SEVERITY_FLOOR: Final[dict[str, str]] = {
    "database_error": "High",
    "api_failure": "High",
    "login_failure": "Medium",
    "payment_issue": "High",
    "security_alert": "High",
    "resource_usage": "Medium",
    "workflow_error": "Medium",
    "user_action": "Low",
    UNKNOWN_CATEGORY: "Medium",
    NORMAL_CATEGORY: "Low",
    WARNING_CATEGORY: "Medium",
    ERROR_CATEGORY: "High",
    CRITICAL_CATEGORY: "Critical",
}

#: Keyword escalation for severity (checked against the normalized text).
SEVERITY_ESCALATION_KEYWORDS: Final[dict[str, tuple[str, str]]] = {
    "Critical": (
        "breach",
        "unauthorized access",
        "compromised",
        "ransomware",
        "data exfiltration",
        "privilege escalation",
        "payment data leak",
    ),
    "High": (
        "outage",
        "unavailable",
        "down",
        "deadlock",
        "disk full",
        "connection pool exhausted",
        "timeout",
        "5xx",
        "crash",
        "failed",
    ),
}

#: Confusion graph used for label noise and for the "commonly confused with" UI.
CONFUSION_NEIGHBOURS: Final[dict[str, tuple[str, ...]]] = {
    "database_error": ("resource_usage", "api_failure"),
    "api_failure": ("workflow_error", "payment_issue"),
    "login_failure": ("security_alert", "user_action"),
    "payment_issue": ("api_failure", "workflow_error"),
    "security_alert": ("login_failure", "database_error"),
    "resource_usage": ("database_error", "api_failure"),
    "workflow_error": ("api_failure", "user_action"),
    "user_action": ("login_failure", "workflow_error"),
}

#: Held-out anomaly families: generated for testing only, never trained on.
UNSEEN_FAMILIES: Final[tuple[str, ...]] = (
    "k8s_eviction_storm",
    "sso_clock_skew",
    "cdn_cache_poisoning",
    "cron_drift",
)
