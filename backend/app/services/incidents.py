"""Incident correlation: time window + service + embedding similarity."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import timedelta
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import SEVERITY_RANK, SEVERITIES, category_label
from app.db.models import Incident, IncidentLog, Log, Prediction, utcnow
from app.realtime import emit
from app.services.llm import get_provider, log_llm_call

SIMILARITY_FLOOR = 0.55
BUCKET_SECONDS = 300


def next_code(db: Session) -> str:
    last_id = db.execute(select(func.max(Incident.id))).scalar_one() or 0
    return f"INC-{last_id + 1:04d}"


def _highest_severity(values: list[str]) -> str:
    return max(values, key=lambda value: SEVERITY_RANK.get(value, 0)) if values else "Medium"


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
    incident = Incident(
        code=next_code(db),
        title=title
        or f"{category_label(category)} clustered across {', '.join(services[:3])}",
        status="open",
        severity=_highest_severity(severities),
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

    llm = provider or get_provider(_settings_from_db(db))
    answer = llm.summarize_incident(
        {
            "code": incident.code,
            "category": category,
            "severity": incident.severity,
            "services": services,
            "log_count": len(logs),
            "window_minutes": max(1, int((ended - started).total_seconds() // 60)),
        },
        [log.raw_text for log in logs[:3]],
    )
    incident.root_cause = answer.root_cause or answer.text
    incident.remediation = json.dumps([{"text": item, "done": False} for item in answer.remediation])
    log_llm_call(
        db,
        task="summarize_incident",
        answer=answer,
        prompt_preview=f"{category} / {', '.join(services)} / {len(logs)} logs",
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


def correlate_recent(
    db: Session,
    pipeline,
    *,
    since_minutes: int = 15,
    min_logs: int = 4,
    max_groups: int = 5,
    provider=None,
) -> list[Incident]:
    """Group unassigned logs by service/category/5-minute bucket, verify with embeddings."""
    since = utcnow() - timedelta(minutes=since_minutes)
    rows = db.execute(
        select(Log, Prediction)
        .join(Prediction, Prediction.log_id == Log.id)
        .outerjoin(IncidentLog, IncidentLog.log_id == Log.id)
        .where(IncidentLog.log_id.is_(None), Log.ts >= since)
        .order_by(Log.ts.asc())
    ).all()
    if not rows:
        return []

    groups: dict[tuple[str, str, int], list[tuple[Log, Prediction]]] = defaultdict(list)
    for log, prediction in rows:
        bucket = int(log.ts.replace(second=0, microsecond=0).timestamp() // BUCKET_SECONDS)
        groups[(log.service, prediction.category, bucket)].append((log, prediction))

    created: list[Incident] = []
    for (_service, category, _bucket), members in sorted(
        groups.items(), key=lambda item: len(item[1]), reverse=True
    ):
        if len(members) < min_logs:
            continue
        if len(created) >= max_groups:
            break
        sample = members[:40]
        vectors = pipeline.embedder.encode([log.normalized_text for log, _ in sample])
        if _mean_pairwise_similarity(np.asarray(vectors)) < SIMILARITY_FLOOR:
            continue
        logs = [log for log, _ in members]
        predictions = {log.id: prediction for log, prediction in members}
        services = sorted({log.service for log in logs})
        created.append(
            create_incident(
                db,
                category=category,
                logs=logs,
                predictions=predictions,
                services=services,
                provider=provider,
            )
        )
    db.flush()
    return created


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
