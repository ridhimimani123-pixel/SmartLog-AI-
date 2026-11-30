from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, get_db, get_settings, require_role
from app.core.config import Settings
from app.db.models import (
    Feedback,
    Incident,
    LLMCall,
    IncidentComment,
    IncidentLog,
    Log,
    Prediction,
    User,
    utcnow,
)
from app.realtime import emit
from app.schemas import CommentIn, FeedbackIn, IncidentPatch
from app.services.audit import record_audit
from app.services.incidents import incident_to_dict
from app.services.llm import (
    TEMPLATE_LABEL,
    get_provider,
    log_llm_call,
    template_summary,
)
from app.services.pdf import incident_pdf

router = APIRouter(prefix="/incidents", tags=["incidents"])
feedback_router = APIRouter(prefix="/feedback", tags=["feedback"])


def _comment_payload(comment: IncidentComment, author: User | None) -> dict:
    return {
        "id": comment.id,
        "body": comment.body,
        "user_id": comment.user_id,
        "author": author.full_name if author else "system",
        "created_at": comment.created_at.isoformat(),
    }


@router.get("")
def list_incidents(
    status: str | None = None,
    severity: str | None = None,
    category: str | None = None,
    q: str | None = None,
    page: int = 1,
    size: int = 25,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    query = select(Incident)
    count_query = select(func.count(Incident.id))
    conditions = []
    if status:
        conditions.append(Incident.status == status)
    if severity:
        conditions.append(Incident.severity == severity)
    if category:
        conditions.append(Incident.category == category)
    if q:
        conditions.append(Incident.title.like(f"%{q}%"))
    for condition in conditions:
        query = query.where(condition)
        count_query = count_query.where(condition)
    total = int(db.execute(count_query).scalar_one())
    rows = db.execute(
        query.order_by(Incident.created_at.desc()).offset((page - 1) * size).limit(size)
    ).scalars()
    items = []
    for incident in rows:
        comments = int(
            db.execute(
                select(func.count(IncidentComment.id)).where(
                    IncidentComment.incident_id == incident.id
                )
            ).scalar_one()
        )
        items.append(incident_to_dict(incident, comment_count=comments))
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/{incident_id}")
def get_incident(
    incident_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    log_rows = db.execute(
        select(Log, Prediction)
        .join(IncidentLog, IncidentLog.log_id == Log.id)
        .outerjoin(Prediction, Prediction.log_id == Log.id)
        .where(IncidentLog.incident_id == incident_id)
        .order_by(Log.ts)
        .limit(200)
    ).all()
    comments = db.execute(
        select(IncidentComment, User)
        .outerjoin(User, IncidentComment.user_id == User.id)
        .where(IncidentComment.incident_id == incident_id)
        .order_by(IncidentComment.created_at)
    ).all()
    timeline = []
    for log, prediction in log_rows:
        timeline.append(
            {
                "log_id": log.id,
                "ts": log.ts.isoformat(),
                "service": log.service,
                "level": log.level,
                "raw_text": log.raw_text,
                "category": prediction.category if prediction else None,
                "severity": prediction.severity if prediction else None,
                "confidence": round(prediction.confidence, 2) if prediction else None,
            }
        )
    payload = incident_to_dict(incident, comment_count=len(comments))
    payload["logs"] = timeline
    payload["comments"] = [_comment_payload(comment, author) for comment, author in comments]
    payload["affected_services"] = json.loads(incident.services or "[]")
    payload["summary_provider"] = db.execute(
        select(LLMCall.provider)
        .where(LLMCall.incident_id == incident_id, LLMCall.task == "summarize_incident")
        .order_by(LLMCall.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return payload


@router.get("/{incident_id}/report.pdf")
def incident_report(
    incident_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    payload = get_incident(incident_id, db=db, _=user)
    pdf = incident_pdf(payload, payload.get("logs", []), payload.get("summary_provider"))
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{payload.get("code", "incident")}-report.pdf"'
        },
    )


@router.patch("/{incident_id}")
def update_incident(
    incident_id: int,
    payload: IncidentPatch,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    changes = payload.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"]:
        incident.status = changes["status"]
        incident.resolved_at = utcnow() if changes["status"] == "resolved" else None
    if "assignee_id" in changes:
        incident.assignee_id = changes["assignee_id"]
    if "root_cause" in changes and changes["root_cause"] is not None:
        incident.root_cause = changes["root_cause"]
    incident.updated_at = utcnow()
    record_audit(
        db,
        user_id=user.id,
        action="incident.update",
        entity_type="incident",
        entity_id=incident.id,
        meta=changes,
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(incident)
    comment_count = int(
        db.execute(
            select(func.count(IncidentComment.id)).where(IncidentComment.incident_id == incident.id)
        ).scalar_one()
    )
    emit(
        "incident.updated",
        {
            "incident_id": incident.id,
            "code": incident.code,
            "status": incident.status,
            "assignee_id": incident.assignee_id,
            "changes": changes,
        },
        room="authenticated",
    )
    return incident_to_dict(incident, comment_count=comment_count)


@router.post("/{incident_id}/comments", status_code=201)
def add_comment(
    incident_id: int,
    payload: CommentIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    comment = IncidentComment(incident_id=incident_id, user_id=user.id, body=payload.body.strip())
    db.add(comment)
    db.flush()
    record_audit(
        db,
        user_id=user.id,
        action="incident.comment",
        entity_type="incident",
        entity_id=incident.id,
        meta={"comment_id": comment.id},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(comment)
    return _comment_payload(comment, user)


@router.post("/{incident_id}/summarize")
def summarize_incident(
    incident_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    sample_logs = [
        row[0]
        for row in db.execute(
            select(Log.raw_text)
            .join(IncidentLog, IncidentLog.log_id == Log.id)
            .where(IncidentLog.incident_id == incident_id)
            .limit(5)
        ).all()
    ]
    provider = get_provider(settings)
    facts = {
        "code": incident.code,
        "category": incident.category,
        "severity": incident.severity,
        "services": json.loads(incident.services or "[]"),
        "log_count": incident.log_count,
        "window_minutes": max(
            1,
            int((incident.window_end - incident.window_start).total_seconds() // 60),
        ),
    }
    if provider is None:
        answer = template_summary(facts, sample_logs)
        label = TEMPLATE_LABEL
    else:
        try:
            answer = provider.summarize_incident(facts, sample_logs)
        except Exception as exc:  # noqa: BLE001 - provider failures are reported, not hidden
            raise HTTPException(status_code=502, detail=f"LLM provider failed: {exc}") from exc
        label = "LLM-suggested, needs review"
    incident.root_cause = answer.root_cause or answer.text
    if answer.remediation:
        incident.remediation = json.dumps(
            [{"text": item, "done": False} for item in answer.remediation]
        )
    incident.updated_at = utcnow()
    log_llm_call(
        db,
        task="summarize_incident",
        answer=answer,
        prompt_preview=f"incident {incident.code}",
        incident_id=incident.id,
    )
    db.commit()
    return {
        "incident_id": incident.id,
        "root_cause": incident.root_cause,
        "remediation": json.loads(incident.remediation),
        "provider": answer.provider,
        "label": label,
    }


@feedback_router.post("", status_code=201)
def create_feedback(
    payload: FeedbackIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    if payload.log_id is None and payload.incident_id is None:
        raise HTTPException(status_code=400, detail="log_id or incident_id is required")
    if payload.action == "correct" and payload.corrected_category is None:
        raise HTTPException(status_code=400, detail="corrected_category is required for a correction")

    prediction = None
    if payload.log_id is not None:
        prediction = db.execute(
            select(Prediction).where(Prediction.log_id == payload.log_id)
        ).scalar_one_or_none()
        if prediction is None:
            raise HTTPException(status_code=404, detail="log has no prediction")
    predicted_category = prediction.category if prediction else "unknown_anomaly"
    predicted_severity = prediction.severity if prediction else "Medium"

    feedback = Feedback(
        log_id=payload.log_id,
        incident_id=payload.incident_id,
        user_id=user.id,
        action=payload.action,
        predicted_category=predicted_category,
        corrected_category=payload.corrected_category,
        predicted_severity=predicted_severity,
        corrected_severity=payload.corrected_severity,
        note=payload.note,
    )
    db.add(feedback)
    db.flush()
    if prediction is not None and payload.action == "correct":
        prediction.category = payload.corrected_category or prediction.category
        if payload.corrected_severity:
            prediction.severity = payload.corrected_severity
    record_audit(
        db,
        user_id=user.id,
        action=f"feedback.{payload.action}",
        entity_type="log" if payload.log_id else "incident",
        entity_id=payload.log_id or payload.incident_id,
        meta={"corrected_category": payload.corrected_category},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(feedback)
    return {
        "id": feedback.id,
        "action": feedback.action,
        "predicted_category": feedback.predicted_category,
        "corrected_category": feedback.corrected_category,
        "created_at": feedback.created_at.isoformat(),
    }


@feedback_router.get("")
def list_feedback(
    page: int = 1,
    size: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    total = int(db.execute(select(func.count(Feedback.id))).scalar_one())
    rows = db.execute(
        select(Feedback).order_by(Feedback.id.desc()).offset((page - 1) * size).limit(size)
    ).scalars()
    return {
        "items": [
            {
                "id": row.id,
                "log_id": row.log_id,
                "incident_id": row.incident_id,
                "action": row.action,
                "predicted_category": row.predicted_category,
                "corrected_category": row.corrected_category,
                "predicted_severity": row.predicted_severity,
                "corrected_severity": row.corrected_severity,
                "note": row.note,
                "used_in_model_run_id": row.used_in_model_run_id,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@feedback_router.get("/summary")
def feedback_summary(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    by_action = {
        action: int(count)
        for action, count in db.execute(
            select(Feedback.action, func.count(Feedback.id)).group_by(Feedback.action)
        ).all()
    }
    corrections = db.execute(
        select(Feedback.corrected_category, func.count(Feedback.id))
        .where(Feedback.corrected_category.is_not(None))
        .group_by(Feedback.corrected_category)
    ).all()
    return {
        "total": sum(by_action.values()),
        "by_action": by_action,
        "corrections_by_category": {category: int(count) for category, count in corrections},
        "pending_for_retrain": int(
            db.execute(
                select(func.count(Feedback.id)).where(
                    Feedback.action == "correct",
                    Feedback.used_in_model_run_id.is_(None),
                )
            ).scalar_one()
        ),
    }
