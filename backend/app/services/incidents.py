"""Incident correlation: log timestamps + service/category + embedding similarity."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import SEVERITY_RANK, SEVERITIES, UNKNOWN_CATEGORY, category_label
from app.db.models import Incident, IncidentLog, LLMCall, Log, Prediction, System, utcnow
from app.realtime import emit
from app.services.llm import get_provider, log_llm_call, template_summary

SIMILARITY_FLOOR = 0.55
#: Two incidents of the same category/service that are this close in time are the
#: same story; new logs are attached instead of opening a duplicate.
MERGE_TOLERANCE = timedelta(minutes=15)
#: Routine activity never deserves an incident, however many lines it has.
ROUTINE_CATEGORIES = frozenset({UNKNOWN_CATEGORY, "user_action"})
#: Levels that are routine by definition, whatever severity was derived for them.
ROUTINE_LEVELS = frozenset({"DEBUG", "INFO"})


def _deserves_incident(log: Log, prediction: Prediction) -> bool:
    """Only Medium and above belong in an incident.

    A Low-severity prediction, or a line whose own level says DEBUG/INFO, is
    routine activity; it must neither open a new incident nor extend one.
    """
    if SEVERITY_RANK.get(prediction.severity, 0) < SEVERITY_RANK["Medium"]:
        return False
    return (log.level or "").upper() not in ROUTINE_LEVELS


def next_code(db: Session) -> str:
    last_id = db.execute(select(func.max(Incident.id))).scalar_one() or 0
    return f"INC-{last_id + 1:04d}"


def _highest_severity(values: list[str]) -> str:
    return max(values, key=lambda value: SEVERITY_RANK.get(value, 0)) if values else "Medium"


def _incident_severity(values: list[str]) -> str:
    """Severity reached by at least 20% of the logs.

    A single alarming line inside a long routine burst must not label the whole
    incident Critical; small groups (where 20% rounds to one log) still keep the
    highest severity they contain.
    """
    if not values:
        return "Medium"
    threshold = max(1, int(len(values) * 0.2))
    for severity in reversed(SEVERITIES):
        if sum(1 for value in values if SEVERITY_RANK.get(value, 0) >= SEVERITY_RANK[severity]) >= threshold:
            return severity
    return "Low"


def _worst(left: str, right: str) -> str:
    return left if SEVERITY_RANK.get(left, 0) >= SEVERITY_RANK.get(right, 0) else right


def _system_names(db: Session, logs: list[Log]) -> list[str]:
    """The systems the logs belong to, so titles name the system, not the source."""
    ids = {log.system_id for log in logs if log.system_id is not None}
    if not ids:
        return []
    rows = db.execute(select(System.name).where(System.id.in_(ids))).scalars().all()
    return [row for row in rows if row]


def create_incident(
    db: Session,
    *,
    category: str,
    logs: list[Log],
    predictions: dict[int, Prediction],
    services: list[str],
    origin: str = "correlation",
    title: str | None = None,
    provider=None,
) -> Incident:
    started = min(log.ts for log in logs)
    ended = max(log.ts for log in logs)
    severities = [predictions[log.id].severity for log in logs if log.id in predictions]
    confidences = [predictions[log.id].confidence for log in logs if log.id in predictions]
    systems = _system_names(db, logs)
    incident = Incident(
        code=next_code(db),
        title=title
        or (
            f"{category_label(category)} on {', '.join(systems[:3])}"
            if systems
            else f"{category_label(category)} clustered across {', '.join(services[:3])}"
        ),
        status="open",
        severity=_incident_severity(severities),
        category=category,
        window_start=started,
        window_end=ended,
        services=json.dumps(services),
        log_count=len(logs),
        avg_confidence=float(np.mean(confidences)) if confidences else 0.0,
        origin=origin,
        first_log_id=logs[0].id,
        last_log_id=logs[-1].id,
    )
    db.add(incident)
    db.flush()

    for log in logs:
        db.add(IncidentLog(incident_id=incident.id, log_id=log.id))

    settings = _settings_from_db(db)
    llm = provider or get_provider(settings)
    facts = {
        "code": incident.code,
        "category": category,
        "severity": incident.severity,
        "services": services,
        "log_count": len(logs),
        "window_minutes": max(1, int((ended - started).total_seconds() // 60)),
    }
    sample_logs = [log.raw_text for log in logs[:3]]
    prompt_preview = f"{category} / {', '.join(services)} / {len(logs)} logs"
    answer = None
    if llm is None:
        answer = template_summary(facts, sample_logs)
    else:
        try:
            answer = llm.summarize_incident(facts, sample_logs)
        except Exception as exc:  # noqa: BLE001 - never fabricate a summary on failure
            db.add(
                LLMCall(
                    task="summarize_incident",
                    provider=llm.name,
                    model=getattr(llm, "model", "") or settings.llm_model,
                    prompt_preview=prompt_preview[:500],
                    ok=False,
                    incident_id=incident.id,
                )
            )
            emit(
                "llm.failed",
                {"incident_id": incident.id, "task": "summarize_incident", "error": str(exc)},
                room="authenticated",
            )
    if answer is not None:
        incident.root_cause = answer.root_cause or answer.text
        if answer.remediation:
            incident.remediation = json.dumps(
                [{"text": item, "done": False} for item in answer.remediation]
            )
        log_llm_call(
            db,
            task="summarize_incident",
            answer=answer,
            prompt_preview=prompt_preview,
            incident_id=incident.id,
        )
    db.flush()
    emit(
        "incident.created",
        {
            "incident_id": incident.id,
            "code": incident.code,
            "title": incident.title,
            "severity": incident.severity,
            "category": incident.category,
            "log_count": incident.log_count,
            "services": services,
        },
        room="authenticated",
    )
    return incident


def _settings_from_db(db: Session):
    """Load the current LLM provider from settings without a request context."""
    from app.core.config import Settings
    from app.db.models import Setting

    settings = Settings()
    row = db.get(Setting, "llm_provider")
    if row is not None:
        try:
            settings.llm_provider = json.loads(row.value)
        except (json.JSONDecodeError, TypeError):
            pass
    return settings


def _mean_pairwise_similarity(vectors: np.ndarray) -> float:
    if len(vectors) < 2:
        return 1.0
    normalized = vectors / np.linalg.norm(vectors, axis=1, keepdims=True).clip(min=1e-9)
    similarity = normalized @ normalized.T
    upper = similarity[np.triu_indices(len(vectors), k=1)]
    return float(np.mean(upper))


def _find_open_incident(
    db: Session,
    *,
    category: str,
    service: str,
    start,
    end,
) -> Incident | None:
    """An open incident of the same category/service whose window is close enough."""
    candidates = db.execute(
        select(Incident)
        .where(
            Incident.status == "open",
            Incident.category == category,
            Incident.window_end >= start - MERGE_TOLERANCE,
            Incident.window_start <= end + MERGE_TOLERANCE,
        )
        .order_by(Incident.window_end.desc())
        .limit(10)
    ).scalars().all()
    for incident in candidates:
        if service in json.loads(incident.services or "[]"):
            return incident
    return None


def _merge_incident(
    db: Session,
    incident: Incident,
    logs: list[Log],
    predictions: dict[int, Prediction],
) -> Incident:
    """Attach new logs to an open incident and refresh its counters."""
    attached = {
        row[0]
        for row in db.execute(
            select(IncidentLog.log_id).where(IncidentLog.incident_id == incident.id)
        ).all()
    }
    added = [
        log
        for log in logs
        if log.id not in attached
        and log.id in predictions
        and _deserves_incident(log, predictions[log.id])
    ]
    if not added:
        return incident
    for log in added:
        db.add(IncidentLog(incident_id=incident.id, log_id=log.id))

    previous_count = incident.log_count
    severities = [predictions[log.id].severity for log in added if log.id in predictions]
    confidences = [predictions[log.id].confidence for log in added if log.id in predictions]
    total = previous_count + len(added)
    if total:
        incident.avg_confidence = (
            incident.avg_confidence * previous_count + sum(confidences)
        ) / total
    incident.log_count = total
    incident.severity = _worst(incident.severity, _incident_severity(severities))
    incident.window_start = min(incident.window_start, min(log.ts for log in added))
    incident.window_end = max(incident.window_end, max(log.ts for log in added))
    first_ids = [log.id for log in added] + ([incident.first_log_id] if incident.first_log_id else [])
    last_ids = [log.id for log in added] + ([incident.last_log_id] if incident.last_log_id else [])
    incident.first_log_id = min(first_ids)
    incident.last_log_id = max(last_ids)
    db.flush()
    emit(
        "incident.updated",
        {
            "incident_id": incident.id,
            "code": incident.code,
            "title": incident.title,
            "severity": incident.severity,
            "category": incident.category,
            "log_count": incident.log_count,
            "services": json.loads(incident.services or "[]"),
        },
        room="authenticated",
    )
    return incident


def correlate_recent(
    db: Session,
    pipeline,
    *,
    since_minutes: int = 15,
    min_logs: int = 4,
    max_groups: int = 10,
    provider=None,
    batch_id: int | None = None,
    origin: str = "correlation",
) -> list[Incident]:
    """Group unassigned logs by category/service on their own timestamps.

    ``batch_id`` correlates exactly the logs an ingest request wrote, so a file
    whose lines are months old is still bundled as one story regardless of
    arrival time. Without it the rolling look-back groups by stored timestamp.
    """
    if batch_id is not None:
        scope = Log.ingest_batch_id == batch_id
    else:
        scope = Log.ts >= utcnow() - timedelta(minutes=since_minutes)
    rows = db.execute(
        select(Log, Prediction)
        .join(Prediction, Prediction.log_id == Log.id)
        .outerjoin(IncidentLog, IncidentLog.log_id == Log.id)
        .where(IncidentLog.log_id.is_(None), scope)
        .order_by(Log.ts.asc(), Log.id.asc())
    ).all()
    if not rows:
        return []

    groups: dict[tuple[str, str], list[tuple[Log, Prediction]]] = defaultdict(list)
    for log, prediction in rows:
        if not _deserves_incident(log, prediction):
            continue
        groups[(prediction.category, log.service or "unknown")].append((log, prediction))

    candidates: list[tuple[str, str, list[tuple[Log, Prediction]]]] = []
    for (category, service), members in sorted(
        groups.items(), key=lambda item: len(item[1]), reverse=True
    ):
        if len(candidates) >= max_groups:
            break
        if len(members) < min_logs or category in ROUTINE_CATEGORIES:
            continue
        severities = [prediction.severity for _log, prediction in members]
        if SEVERITY_RANK.get(_highest_severity(severities), 0) < SEVERITY_RANK["Medium"]:
            continue
        candidates.append((category, service, members))

    # Similarity verification only matters for the rolling look-back path. A file
    # import is already grouped by its own category labels, and re-encoding its
    # samples is the single most expensive step of the request.
    if batch_id is None:
        samples = [members[:40] for _category, _service, members in candidates]
        sample_texts = [log.normalized_text for sample in samples for log, _ in sample]
        vectors = (
            np.asarray(pipeline.embedder.encode(sample_texts), dtype=float)
            if sample_texts
            else None
        )
    else:
        samples = [[] for _ in candidates]
        vectors = None

    touched: list[Incident] = []
    offset = 0
    for (category, service, members), sample in zip(candidates, samples):
        group_vectors = vectors[offset : offset + len(sample)] if vectors is not None else None
        offset += len(sample)
        if group_vectors is not None and _mean_pairwise_similarity(group_vectors) < SIMILARITY_FLOOR:
            continue
        logs = [log for log, _ in members]
        predictions = {log.id: prediction for log, prediction in members}
        services = sorted({log.service for log in logs})
        existing = _find_open_incident(
            db,
            category=category,
            service=service,
            start=logs[0].ts,
            end=logs[-1].ts,
        )
        if existing is not None:
            touched.append(_merge_incident(db, existing, logs, predictions))
            continue
        touched.append(
            create_incident(
                db,
                category=category,
                logs=logs,
                predictions=predictions,
                services=services,
                origin=origin,
                provider=provider,
            )
        )
    db.flush()
    return touched


def incident_to_dict(incident: Incident, *, comment_count: int = 0) -> dict[str, Any]:
    return {
        "id": incident.id,
        "code": incident.code,
        "title": incident.title,
        "status": incident.status,
        "severity": incident.severity,
        "category": incident.category,
        "window_start": incident.window_start.isoformat(),
        "window_end": incident.window_end.isoformat(),
        "services": json.loads(incident.services or "[]"),
        "log_count": incident.log_count,
        "avg_confidence": round(incident.avg_confidence, 2),
        "root_cause": incident.root_cause,
        "remediation": json.loads(incident.remediation or "[]"),
        "assignee_id": incident.assignee_id,
        "origin": incident.origin,
        "created_at": incident.created_at.isoformat(),
        "updated_at": incident.updated_at.isoformat(),
        "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
        "comment_count": comment_count,
    }


def valid_severity(value: str) -> str:
    return value if value in SEVERITIES else "Medium"
