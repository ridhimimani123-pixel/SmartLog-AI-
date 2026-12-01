"""Severity derivation, shared by the dataset generator and the serving pipeline.

`severity = max(level_severity, category_floor, keyword_escalation)`, with an
optional guard: a Critical verdict that the model is not confident about is
capped at High and flagged `unconfirmed`, so the dashboard never shows a
"Critical" that the AI itself doubts.
"""

from __future__ import annotations

import re
from functools import lru_cache

from app.core.constants import (
    CATEGORY_SEVERITY_FLOOR,
    LEVEL_SEVERITY,
    SEVERITIES,
    SEVERITY_ESCALATION_KEYWORDS,
    SEVERITY_RANK,
)

#: A line's own level bounds how severe it can be. Routine INFO/DEBUG/NOTICE
#: lines (Apache `[notice]`, syslog info) must never surface as Medium or higher,
#: and a WARN cannot become Critical just because of its category.
LEVEL_SEVERITY_CAP: dict[str, str] = {
    "DEBUG": "Low",
    "INFO": "Low",
    "WARN": "High",
    "ERROR": "Critical",
    "CRITICAL": "Critical",
}

__all__ = ["derive_severity", "escalation_hits", "LEVEL_SEVERITY_CAP"]


@lru_cache(maxsize=64)
def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    return re.compile(rf"\b{re.escape(keyword)}\b")


def escalation_hits(normalized_text: str) -> dict[str, list[str]]:
    """Return the escalation keywords present in the text, grouped by severity."""
    hits: dict[str, list[str]] = {}
    for severity in ("High", "Critical"):
        found = [kw for kw in SEVERITY_ESCALATION_KEYWORDS.get(severity, ()) if _keyword_pattern(kw).search(normalized_text)]
        if found:
            hits[severity] = found
    return hits


def derive_severity(
    level: str | None,
    category: str,
    normalized_text: str,
    confidence: float | None = None,
) -> tuple[str, bool]:
    """Return ``(severity, unconfirmed)`` for a classified log.

    ``level`` may be ``None``: a line that declares no level gets no level floor
    and no level cap, so its severity comes from the category alone.
    """
    declared = (level or "").upper()
    rank = SEVERITY_RANK[LEVEL_SEVERITY.get(declared, "Low")]
    rank = max(rank, SEVERITY_RANK[CATEGORY_SEVERITY_FLOOR.get(category, "Medium")])
    hits = escalation_hits(normalized_text)
    for severity in ("High", "Critical"):
        if severity in hits:
            rank = max(rank, SEVERITY_RANK[severity])

    cap = LEVEL_SEVERITY_CAP.get(declared)
    if cap is not None:
        rank = min(rank, SEVERITY_RANK[cap])

    severity = SEVERITIES[rank]
    unconfirmed = False
    if severity == "Critical" and confidence is not None and confidence < 60.0:
        severity = "High"
        unconfirmed = True
    return severity, unconfirmed
