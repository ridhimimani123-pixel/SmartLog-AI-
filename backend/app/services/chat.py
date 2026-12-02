"""Rule-based answering for Ask SmartLog.

No LLM is required: questions are answered by querying the stored incidents and
logs in SQLite. Every answer cites the real incident codes it used.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Incident, IncidentLog, Log, System
from app.services.llm import LLMAnswer


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _incident_services(incident: Incident) -> list[str]:
    try:
        return [str(item) for item in json.loads(incident.services or "[]")]
    except (json.JSONDecodeError, TypeError):
        return []


def _load_incidents(db: Session) -> list[Incident]:
    return list(db.execute(select(Incident).order_by(Incident.created_at.desc())).scalars())


def _logs_by_incident(db: Session) -> dict[int, list[Log]]:
    result: dict[int, list[Log]] = defaultdict(list)
    rows = db.execute(
        select(IncidentLog.incident_id, Log).join(Log, Log.id == IncidentLog.log_id)
    ).all()
    for incident_id, log in rows:
        result[int(incident_id)].append(log)
    return result


def _distinct_services(db: Session, incidents: list[Incident]) -> list[str]:
    values: set[str] = set()
    for incident in incidents:
        values.update(_incident_services(incident))
    for service in db.execute(select(Log.service).distinct()).scalars():
        if service:
            values.add(str(service))
    return sorted(values, key=len, reverse=True)


def _distinct_systems(db: Session) -> list[str]:
    return sorted(
        (str(name) for (name,) in db.execute(select(System.name)).all() if name),
        key=len,
        reverse=True,
    )


def _name_in_question(name: str, question: str) -> bool:
    if len(name) < 2:
        return False
    try:
        return re.search(r"\b" + re.escape(name) + r"\b", question, re.IGNORECASE) is not None
    except re.error:
        return name.lower() in question.lower()


def _detected_names(question: str, services: list[str], systems: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for name in services + systems:
        if _name_in_question(name, question) and name.lower() not in seen:
            seen.add(name.lower())
            found.append(name)
    return found


def _incident_contains_text(incident: Incident, needle: str, logs: list[Log]) -> bool:
    needle = needle.lower().strip()
    if not needle:
        return True
    haystacks = [
        incident.title or "",
        incident.category or "",
        incident.root_cause or "",
        " ".join(_incident_services(incident)),
    ]
    if any(needle in text.lower() for text in haystacks):
        return True
    for log in logs:
        if needle in (log.raw_text or "").lower() or needle in (log.normalized_text or "").lower():
            return True
    return False


def _in_time_window(incident: Incident, cutoff: datetime) -> bool:
    return (
        incident.created_at >= cutoff
        or incident.window_start >= cutoff
        or incident.window_end >= cutoff
    )


def _extract_why_keyword(question: str) -> str | None:
    lowered = question.lower()
    if not re.search(r"\bwhy\b", lowered):
        return None
    match = re.search(
        r"why (?:did|does|is|are|was|were) (.+?) (?:fail|failed|failing|error|crash|crashed|timeout|timed out|down|outage|break|broke)\b",
        lowered,
    )
    if match:
        return match.group(1).strip(" ?.,!")
    # Fallback: drop common words.
    tokens = re.sub(r"[^a-z0-9 ]+", " ", lowered).split()
    stop = {"why", "did", "does", "is", "are", "was", "were", "fail", "failed", "failing",
            "error", "crash", "crashed", "timeout", "down", "outage", "break", "broke",
            "the", "a", "an", "at", "to", "for", "in", "on", "of", "with", "my", "our"}
    keyword = " ".join(token for token in tokens if token not in stop)
    return keyword.strip() or None


def _time_cutoff(question: str) -> datetime | None:
    lowered = question.lower()
    now = _now()
    if "today" in lowered:
        return datetime(now.year, now.month, now.day)
    if "last hour" in lowered or "past hour" in lowered or "last 60" in lowered:
        return now - timedelta(hours=1)
    if ("last 24" in lowered or "past 24" in lowered or "24h" in lowered
            or "24 hours" in lowered or "last day" in lowered):
        return now - timedelta(hours=24)
    return None


def _format_incident(incident: Incident) -> str:
    services = ", ".join(_incident_services(incident)) or "unknown"
    return (
        f"{incident.code}: {incident.title} | severity={incident.severity}, status={incident.status}, "
        f"category={incident.category}, services={services}, logs={incident.log_count}, "
        f"created={incident.created_at.isoformat(timespec='seconds')}, "
        f"window={incident.window_start.isoformat(timespec='seconds')} to "
        f"{incident.window_end.isoformat(timespec='seconds')}"
    )


NO_MATCH_TEXT = "I couldn't find that in the stored incidents."


def rule_based_answer(db: Session, question: str) -> LLMAnswer:
    incidents = _load_incidents(db)
    logs_by_incident = _logs_by_incident(db)
    services = _distinct_services(db, incidents)
    systems = _distinct_systems(db)

    lowered = question.lower()
    wants_open = any(word in lowered for word in ("open", "unresolved", "active", "not resolved"))
    wants_critical = "critical" in lowered
    wants_high = "high" in lowered
    top_categories = any(phrase in lowered for phrase in ("top categor", "categories", "by category",
                                                          "most common", "frequent"))
    latest = any(word in lowered for word in ("latest", "most recent", "newest"))
    why_keyword = _extract_why_keyword(question)
    cutoff = _time_cutoff(question)
    names = _detected_names(question, services, systems)

    filtered = list(incidents)
    applied_filter = False

    if cutoff is not None:
        filtered = [inc for inc in filtered if _in_time_window(inc, cutoff)]
        applied_filter = True
    if wants_open:
        if "unresolved" in lowered or "active" in lowered or "not resolved" in lowered:
            filtered = [inc for inc in filtered if inc.status != "resolved"]
        else:
            filtered = [inc for inc in filtered if inc.status == "open"]
        applied_filter = True
    if wants_critical or wants_high:
        wanted = set()
        if wants_critical:
            wanted.add("Critical")
        if wants_high:
            wanted.add("High")
        filtered = [inc for inc in filtered if inc.severity in wanted]
        applied_filter = True
    if names:
        filtered = [inc for inc in filtered if any(
            name.lower() in [s.lower() for s in _incident_services(inc)]
            or name.lower() in (inc.title or "").lower()
            or name.lower() in (inc.category or "").lower()
            or (inc.root_cause is not None and name.lower() in inc.root_cause.lower())
            for name in names
        )]
        applied_filter = True
    if why_keyword:
        filtered = [inc for inc in filtered if _incident_contains_text(
            inc, why_keyword, logs_by_incident.get(inc.id, [])
        )]
        applied_filter = True
    if top_categories:
        applied_filter = True
    if latest:
        applied_filter = True
    if "count" in lowered or "how many" in lowered or "number of" in lowered:
        applied_filter = True
    if "incident" in lowered:
        applied_filter = True

    if not applied_filter:
        filtered = []

    # Latest ordering.
    ordered = sorted(filtered, key=lambda inc: (inc.created_at, inc.window_end), reverse=True)

    if not ordered:
        examples = [
            "Which incidents are open?",
            "How many incidents are critical?",
            "Why did billing fail?",
        ]
        text = (
            f"{NO_MATCH_TEXT}\n"
            "Try: " + "; ".join(f'"{example}"' for example in examples) + "."
        )
        return LLMAnswer(text=text, citations=[], provider="rule_based", model="rule_based")

    lines: list[str] = []
    if why_keyword:
        lines.append(f"Found {len(ordered)} incident(s) related to '{why_keyword}':")
    elif names:
        lines.append(f"Found {len(ordered)} incident(s) for {', '.join(names)}:")
    elif cutoff is not None:
        lines.append(f"Found {len(ordered)} incident(s) in the requested time window:")
    elif wants_open:
        lines.append(f"Found {len(ordered)} open/unresolved incident(s):")
    elif wants_critical or wants_high:
        lines.append(f"Found {len(ordered)} incident(s) with the requested severity:")
    else:
        lines.append(f"Found {len(ordered)} incident(s):")

    if top_categories:
        lines.append("Top categories by incident count:")
        for category, count in Counter(inc.category for inc in ordered).most_common():
            lines.append(f"- {category}: {count}")

    if latest and not top_categories:
        lines.append("Latest incident:")
        lines.append(f"- {_format_incident(ordered[0])}")
    else:
        for incident in ordered[:10]:
            lines.append(f"- {_format_incident(incident)}")
        if len(ordered) > 10:
            lines.append(f"... and {len(ordered) - 10} more.")

    citations = [
        {"incident_id": incident.id, "code": incident.code, "snippet": incident.title}
        for incident in ordered[:20]
    ]
    return LLMAnswer(
        text="\n".join(lines),
        citations=citations,
        provider="rule_based",
        model="rule_based",
    )
