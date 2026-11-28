"""Persist pipeline results. The UI never recomputes a classification."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Log, ModelRun, Prediction, System, utcnow
from app.realtime import emit


def system_lookup(db: Session) -> dict[str, int]:
    return {row.key: row.id for row in db.execute(select(System)).scalars()}


def active_model_run_id(db: Session) -> int | None:
    return db.execute(select(ModelRun.id).where(ModelRun.is_active.is_(True))).scalar_one_or_none()


def _token_contributions(result: Any) -> list[dict[str, Any]]:
    explanation = result.explanation or {}
    items: list[dict[str, Any]] = []
    for entry in explanation.get("supporting", []):
        items.append({**entry, "direction": "for"})
    for entry in explanation.get("opposing", []):
        items.append({**entry, "direction": "against"})
    return items


def store_result(
    db: Session,
    result: Any,
    *,
    raw_text: str,
    ts: datetime | None = None,
    system_key: str | None = None,
    service: str,
    host: str | None,
    level: str,
    source: str,
    upload_id: int | None = None,
    model_run_id: int | None = None,
    systems: dict[str, int] | None = None,
) -> tuple[Log, Prediction]:
    systems = systems or system_lookup(db)
    log = Log(
        ts=ts or utcnow(),
        system_id=systems.get(system_key or ""),
        service=service[:80],
        host=(host or None) and str(host)[:80],
        level=level,
        raw_text=raw_text,
        normalized_text=result.normalized,
        masked=json.dumps(getattr(result, "masked", {}) or {}),
        source=source,
        ingest_batch_id=upload_id,
    )
    db.add(log)
    db.flush()

    prediction = Prediction(
        log_id=log.id,
        model_run_id=model_run_id if model_run_id is not None else active_model_run_id(db),
        category=result.category,
        severity=result.severity,
        confidence=float(result.confidence),
        band=result.band,
        abstained=bool(result.abstained),
        top3=json.dumps([dict(item) for item in result.top3]),
        p1=float(result.probability),
        margin=float(result.margin),
        entropy=float(result.entropy),
        ood_distance=float(result.ood_distance),
        ood_risk=float(result.ood_risk),
        stage_used=result.stage_used,
        rule_id=(result.rule or {}).get("rule_id"),
        stage_trail=json.dumps([item.to_dict() for item in result.trail]),
        token_contributions=json.dumps(_token_contributions(result)),
        similar_logs=json.dumps([dict(item) for item in result.similar]),
        llm=json.dumps(
            {
                "suggested": bool(getattr(result, "llm_suggested", False)),
                "needs_review": bool(getattr(result, "needs_review", False)),
            }
        )
        if getattr(result, "llm_suggested", False)
        else None,
        severity_unconfirmed=bool(result.severity_unconfirmed),
        latency_ms=float(result.latency_ms),
    )
    db.add(prediction)
    db.flush()

    emit(
        "log.classified",
        {
            "log_id": log.id,
            "prediction_id": prediction.id,
            "category": prediction.category,
            "severity": prediction.severity,
            "confidence": round(prediction.confidence, 2),
            "band": prediction.band,
            "abstained": prediction.abstained,
            "stage_used": prediction.stage_used,
            "service": log.service,
            "ts": log.ts.isoformat(),
        },
        room="authenticated",
    )
    return log, prediction


def classify_and_store(
    db: Session,
    pipeline,
    *,
    text: str,
    level: str = "ERROR",
    system_key: str | None = None,
    service: str = "manual-ingest",
    host: str | None = None,
    source: str = "manual",
    upload_id: int | None = None,
    explain: bool | None = None,
    systems: dict[str, int] | None = None,
    model_run_id: int | None = None,
) -> tuple[Any, Log, Prediction]:
    result = pipeline.classify(text, level=level, explain=explain)
    log, prediction = store_result(
        db,
        result,
        raw_text=text,
        system_key=system_key,
        service=service,
        host=host,
        level=level,
        source=source,
        upload_id=upload_id,
        systems=systems,
        model_run_id=model_run_id,
    )
    return result, log, prediction
