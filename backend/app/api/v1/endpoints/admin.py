from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_db, require_role
from app.db.models import AuditLog, Job, Setting, User, utcnow
from app.schemas import SettingsUpdateIn
from app.services.audit import record_audit

router = APIRouter(prefix="/admin", tags=["admin"])

EDITABLE_KEYS = {
    "confidence_bands",
    "confidence_weights",
    "ood_threshold",
    "abstain_probability",
    "ood_abstain_probability",
    "novelty_sensitivity",
    "dbscan_params",
    "llm_provider",
    "simulator_params",
    "theme_default",
    "category_floors",
}


@router.get("/settings")
def get_settings_values(
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin")),
) -> dict:
    rows = db.execute(select(Setting).order_by(Setting.key)).scalars()
    return {
        "items": [
            {
                "key": row.key,
                "value": json.loads(row.value),
                "updated_at": row.updated_at.isoformat(),
            }
            for row in rows
        ]
    }


@router.put("/settings")
def update_settings(
    payload: SettingsUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
) -> dict:
    unknown = set(payload.values) - EDITABLE_KEYS
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown setting keys: {sorted(unknown)}")
    for key, value in payload.values.items():
        row = db.get(Setting, key)
        if row is None:
            row = Setting(key=key, value=json.dumps(value), updated_by=user.id)
            db.add(row)
        else:
            row.value = json.dumps(value)
            row.updated_by = user.id
            row.updated_at = utcnow()
    record_audit(
        db,
        user_id=user.id,
        action="settings.update",
        entity_type="settings",
        entity_id=None,
        meta={"keys": sorted(payload.values)},
        ip=client_ip(request),
    )
    db.commit()
    return {"updated": sorted(payload.values)}


@router.get("/audit")
def list_audit(
    action: str | None = None,
    entity_type: str | None = None,
    page: int = 1,
    size: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin")),
) -> dict:
    query = select(AuditLog, User.email).outerjoin(User, AuditLog.user_id == User.id)
    count_query = select(func.count(AuditLog.id))
    if action:
        query = query.where(AuditLog.action == action)
        count_query = count_query.where(AuditLog.action == action)
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
        count_query = count_query.where(AuditLog.entity_type == entity_type)
    total = int(db.execute(count_query).scalar_one())
    rows = db.execute(
        query.order_by(AuditLog.created_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return {
        "items": [
            {
                "id": entry.id,
                "user_id": entry.user_id,
                "email": email,
                "action": entry.action,
                "entity_type": entry.entity_type,
                "entity_id": entry.entity_id,
                "meta": json.loads(entry.meta or "{}"),
                "ip": entry.ip,
                "created_at": entry.created_at.isoformat(),
            }
            for entry, email in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/jobs")
def list_jobs(
    page: int = 1,
    size: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin")),
) -> dict:
    total = int(db.execute(select(func.count(Job.id))).scalar_one())
    rows = db.execute(
        select(Job).order_by(Job.id.desc()).offset((page - 1) * size).limit(size)
    ).scalars()
    return {
        "items": [
            {
                "id": job.id,
                "kind": job.kind,
                "status": job.status,
                "progress": job.progress,
                "payload": json.loads(job.payload or "{}"),
                "result": json.loads(job.result or "{}"),
                "error": job.error,
                "started_at": job.started_at.isoformat() if job.started_at else None,
                "finished_at": job.finished_at.isoformat() if job.finished_at else None,
            }
            for job in rows
        ],
        "total": total,
    }
