from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import (
    client_ip,
    get_current_user,
    get_db,
    get_pipeline,
    require_role,
)
from app.db.models import Log, Prediction, System, User
from app.realtime import emit
from app.schemas import ClassifyIn, ClassifyOut, LogDetail, LogOut
from app.api.v1.endpoints.uploads import infer_level
from app.services.alerts import evaluate_rules
from app.services.fields import extract_service
from app.services.audit import record_audit
from app.services.ingest import store_result

router = APIRouter(prefix="/logs", tags=["logs"])


def _prediction_payload(prediction: Prediction) -> dict:
    return {
        "id": prediction.id,
        "category": prediction.category,
        "severity": prediction.severity,
        "confidence": round(prediction.confidence, 4),
        "band": prediction.band,
        "abstained": prediction.abstained,
        "top3": json.loads(prediction.top3 or "[]"),
        "p1": prediction.p1,
        "margin": prediction.margin,
        "entropy": prediction.entropy,
        "ood_distance": prediction.ood_distance,
        "ood_risk": prediction.ood_risk,
        "stage_used": prediction.stage_used,
        "rule_id": prediction.rule_id,
        "stage_trail": json.loads(prediction.stage_trail or "[]"),
        "token_contributions": json.loads(prediction.token_contributions or "[]"),
        "similar_logs": json.loads(prediction.similar_logs or "[]"),
        "llm": json.loads(prediction.llm) if prediction.llm else None,
        "severity_unconfirmed": prediction.severity_unconfirmed,
        "latency_ms": prediction.latency_ms,
        "created_at": prediction.created_at.isoformat(),
    }


@router.post("/classify", response_model=ClassifyOut)
async def classify(
    payload: ClassifyIn,
    request: Request,
    db: Session = Depends(get_db),
    pipeline=Depends(get_pipeline),
    user: User = Depends(require_role("admin", "analyst")),
) -> ClassifyOut:
    level = payload.level or infer_level(payload.text)
    result = await run_in_threadpool(
        pipeline.classify, payload.text, level=level, explain=True
    )
    log_id = prediction_id = None
    if payload.persist:
        log, prediction = store_result(
            db,
            result,
            raw_text=payload.text,
            system_key=payload.system,
            system_name=payload.system,
            service=extract_service(payload.text) or payload.system,
            host=None,
            level=level,
            source="api",
        )
        evaluate_rules(db, log, prediction)
        record_audit(
            db,
            user_id=user.id,
            action="log.classify",
            entity_type="log",
            entity_id=log.id,
            meta={"category": prediction.category, "confidence": round(prediction.confidence, 2)},
            ip=client_ip(request),
        )
        db.commit()
        log_id, prediction_id = log.id, prediction.id
        emit(
            "pipeline.stage",
            {"log_id": log.id, "trail": [item.to_dict() for item in result.trail]},
            room="authenticated",
        )
    return ClassifyOut(log_id=log_id, prediction_id=prediction_id, result=result.to_dict())


@router.get("", response_model=dict)
def list_logs(
    category: str | None = None,
    severity: str | None = None,
    level: str | None = None,
    system: str | None = None,
    band: str | None = None,
    service: str | None = None,
    q: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    order: Literal["ingested"] | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    query = (
        select(Log, Prediction, System)
        .join(Prediction, Prediction.log_id == Log.id)
        .outerjoin(System, Log.system_id == System.id)
    )
    count_query = select(func.count(Log.id)).join(Prediction, Prediction.log_id == Log.id)
    conditions = []
    if category:
        conditions.append(Prediction.category == category)
    if severity:
        conditions.append(Prediction.severity == severity)
    if level:
        conditions.append(Log.level == level)
    if band:
        conditions.append(Prediction.band == band)
    if service:
        conditions.append(Log.service == service)
    if system:
        query = query.where(System.key == system)
        count_query = count_query.join(System, Log.system_id == System.id).where(System.key == system)
    if q:
        conditions.append(Log.raw_text.like(f"%{q}%"))
    if start:
        conditions.append(Log.ts >= start)
    if end:
        conditions.append(Log.ts <= end)
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)

    total = int(db.execute(count_query).scalar_one())
    # ``order=ingested`` follows arrival order (the row insert order), which is
    # what the live monitor shows; the default stays the event-time order so
    # replayed files are read chronologically.
    if order == "ingested":
        query = query.order_by(Log.created_at.desc(), Log.id.desc())
    else:
        query = query.order_by(Log.ts.desc())
    rows = db.execute(query.offset((page - 1) * size).limit(size)).all()
    items = [
        LogOut(
            id=log.id,
            ts=log.ts,
            system=system_row.key if system_row else None,
            service=log.service,
            host=log.host,
            level=log.level,
            raw_text=log.raw_text,
            normalized_text=log.normalized_text,
            source=log.source,
            category=prediction.category,
            severity=prediction.severity,
            confidence=round(prediction.confidence, 2),
            band=prediction.band,
            stage_used=prediction.stage_used,
            abstained=prediction.abstained,
        ).model_dump()
        for log, prediction, system_row in rows
    ]
    return {"items": items, "total": total, "page": page, "size": size, "pages": (total + size - 1) // size}


@router.get("/{log_id}", response_model=LogDetail)
def get_log(
    log_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> LogDetail:
    row = db.execute(
        select(Log, Prediction, System)
        .join(Prediction, Prediction.log_id == Log.id)
        .outerjoin(System, Log.system_id == System.id)
        .where(Log.id == log_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="log not found")
    log, prediction, system_row = row
    return LogDetail(
        id=log.id,
        ts=log.ts,
        system=system_row.key if system_row else None,
        service=log.service,
        host=log.host,
        level=log.level,
        raw_text=log.raw_text,
        normalized_text=log.normalized_text,
        source=log.source,
        category=prediction.category,
        severity=prediction.severity,
        confidence=round(prediction.confidence, 2),
        band=prediction.band,
        stage_used=prediction.stage_used,
        abstained=prediction.abstained,
        prediction=_prediction_payload(prediction),
        masked=json.loads(log.masked or "{}"),
    )
