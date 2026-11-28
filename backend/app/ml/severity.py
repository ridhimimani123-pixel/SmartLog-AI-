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

__all__ = ["derive_severity", "escalation_hits"]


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
    level: str,
    category: str,
    normalized_text: str,
    confidence: float | None = None,
) -> tuple[str, bool]:
    """Return ``(severity, unconfirmed)`` for a classified log."""
    rank = SEVERITY_RANK[LEVEL_SEVERITY.get(level.upper(), "Low")]
    rank = max(rank, SEVERITY_RANK[CATEGORY_SEVERITY_FLOOR.get(category, "Medium")])
    hits = escalation_hits(normalized_text)
    for severity in ("High", "Critical"):
        if severity in hits:
            rank = max(rank, SEVERITY_RANK[severity])

    severity = SEVERITIES[rank]
    unconfirmed = False
    if severity == "Critical" and confidence is not None and confidence < 60.0:
        severity = "High"
        unconfirmed = True
    return severity, unconfirmed
