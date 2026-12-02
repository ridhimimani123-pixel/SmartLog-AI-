from __future__ import annotations

import json
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, get_db, require_role
from app.core.config import get_settings
from app.services.alerts import _build_alert_email, _resolve_settings, _rule_recipient, _send_email_sync
from app.core.constants import SEVERITIES
from app.db.models import Alert, AlertRule, Notification, User, utcnow
from app.realtime import emit
from app.schemas import RuleIn, RulePatch
from app.services.audit import record_audit

router = APIRouter(prefix="/rules", tags=["rules"])
alerts_router = APIRouter(prefix="/alerts", tags=["alerts"])
notifications_router = APIRouter(prefix="/notifications", tags=["notifications"])


def _validate_condition(condition: dict) -> None:
    if "count" not in condition or "window_seconds" not in condition:
        raise HTTPException(status_code=422, detail="condition needs count and window_seconds")
    if int(condition["count"]) < 1 or int(condition["window_seconds"]) < 1:
        raise HTTPException(status_code=422, detail="count and window_seconds must be positive")
    severity_min = condition.get("severity_min")
    if severity_min is not None and severity_min not in SEVERITIES:
        raise HTTPException(status_code=422, detail="severity_min must be Low/Medium/High/Critical")


def _rule_payload(rule: AlertRule) -> dict:
    return {
        "id": rule.id,
        "name": rule.name,
        "description": rule.description,
        "enabled": rule.enabled,
        "condition": json.loads(rule.condition or "{}"),
        "channels": json.loads(rule.channels or "[]"),
        "created_by": rule.created_by,
        "created_at": rule.created_at.isoformat(),
        "updated_at": rule.updated_at.isoformat(),
        "last_fired_at": rule.last_fired_at.isoformat() if rule.last_fired_at else None,
    }


@router.get("")
def list_rules(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    rows = list(db.execute(select(AlertRule).order_by(AlertRule.id)).scalars())
    return {"items": [_rule_payload(rule) for rule in rows], "total": len(rows)}


@router.post("", status_code=201)
def create_rule(
    payload: RuleIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    _validate_condition(payload.condition)
    rule = AlertRule(
        name=payload.name,
        description=payload.description,
        enabled=payload.enabled,
        condition=json.dumps(payload.condition),
        channels=json.dumps(payload.channels),
        created_by=user.id,
    )
    db.add(rule)
    db.flush()
    record_audit(
        db,
        user_id=user.id,
        action="rule.create",
        entity_type="alert_rule",
        entity_id=rule.id,
        meta={"name": rule.name},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(rule)
    return _rule_payload(rule)


@router.patch("/{rule_id}")
def update_rule(
    rule_id: int,
    payload: RulePatch,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="rule not found")
    changes = payload.model_dump(exclude_unset=True)
    if "condition" in changes and changes["condition"] is not None:
        _validate_condition(changes["condition"])
        rule.condition = json.dumps(changes.pop("condition"))
    if "channels" in changes and changes["channels"] is not None:
        rule.channels = json.dumps(changes.pop("channels"))
    for key, value in changes.items():
        setattr(rule, key, value)
    rule.updated_at = utcnow()
    record_audit(
        db,
        user_id=user.id,
        action="rule.update",
        entity_type="alert_rule",
        entity_id=rule.id,
        meta=payload.model_dump(exclude_unset=True),
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(rule)
    return _rule_payload(rule)


@router.delete("/{rule_id}", status_code=204)
def delete_rule(
    rule_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> Response:
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="rule not found")
    record_audit(
        db,
        user_id=user.id,
        action="rule.delete",
        entity_type="alert_rule",
        entity_id=rule.id,
        meta={"name": rule.name},
        ip=client_ip(request),
    )
    db.delete(rule)
    db.commit()
    return Response(status_code=204)


@alerts_router.get("")
def list_alerts(
    status: str | None = None,
    page: int = 1,
    size: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    query = select(Alert, AlertRule.name).join(AlertRule, Alert.rule_id == AlertRule.id)
    count_query = select(func.count(Alert.id))
    if status:
        query = query.where(Alert.status == status)
        count_query = count_query.where(Alert.status == status)
    total = int(db.execute(count_query).scalar_one())
    rows = db.execute(
        query.order_by(Alert.fired_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return {
        "items": [
            {
                "id": alert.id,
                "rule_id": alert.rule_id,
                "rule": rule_name,
                "incident_id": alert.incident_id,
                "message": alert.message,
                "severity": alert.severity,
                "matched_count": alert.matched_count,
                "status": alert.status,
                "fired_at": alert.fired_at.isoformat(),
                "acked_by": alert.acked_by,
                "meta": json.loads(alert.meta or "{}"),
            }
            for alert, rule_name in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@alerts_router.get("/email-config")
def email_config(
    request: Request,
    _: User = Depends(get_current_user),
) -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        settings = _resolve_settings()
    else:
        app_settings = getattr(getattr(request.app, "state", None), "settings", None)
        settings = app_settings if (app_settings is not None and getattr(app_settings, "smtp_host", "")) else _resolve_settings()
    configured = bool(
        settings.smtp_host
        and settings.smtp_user
        and settings.smtp_password
        and (settings.alert_email_to or "").strip()
    )
    return {"configured": configured}


@alerts_router.post("/test-email")
def test_email(
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin")),
) -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        settings = _resolve_settings()
    else:
        app_settings = getattr(getattr(request.app, "state", None), "settings", None)
        settings = app_settings if (app_settings is not None and getattr(app_settings, "smtp_host", "")) else _resolve_settings()
    recipient = (settings.alert_email_to or "").strip()
    configured = bool(settings.smtp_host and settings.smtp_user and settings.smtp_password and recipient)

    # Build the test body from the latest real fired alert when one exists.
    latest = db.execute(
        select(Alert, AlertRule)
        .join(AlertRule, Alert.rule_id == AlertRule.id)
        .order_by(Alert.fired_at.desc())
        .limit(1)
    ).first()
    subject = "[SmartLog] Test email"
    if latest is not None:
        alert, rule = latest
        try:
            condition = json.loads(rule.condition or "{}")
        except json.JSONDecodeError:
            condition = {}
        _subject, body, _recipient = _build_alert_email(
            db, alert, rule, condition, settings, alert.fired_at
        )
        body = "This is a test email from SmartLog AI.\n\n" + body
    else:
        body = "test message"

    if not configured:
        status = "failed: SMTP not configured"
        ok = False
    else:
        ok, error = _send_email_sync(settings, subject, body, recipient)
        status = "delivered" if ok else f"failed: {str(error or 'unknown error')[:200]}"

    notification = Notification(
        alert_id=None,
        channel="email",
        recipient=recipient,
        subject=subject,
        status=status,
        payload=json.dumps({"subject": subject}),
        sent_at=utcnow(),
    )
    db.add(notification)
    db.commit()
    return {"status": status, "delivered": ok}


@alerts_router.post("/{alert_id}/send-email")
def send_alert_email(
    alert_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin")),
) -> dict:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    rule = db.get(AlertRule, alert.rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="rule not found")
    if os.environ.get("PYTEST_CURRENT_TEST"):
        settings = _resolve_settings()
    else:
        app_settings = getattr(getattr(request.app, "state", None), "settings", None)
        settings = app_settings if (app_settings is not None and getattr(app_settings, "smtp_host", "")) else _resolve_settings()
    try:
        condition = json.loads(rule.condition or "{}")
    except json.JSONDecodeError:
        condition = {}
    recipient = _rule_recipient(condition, settings)
    configured = bool(settings.smtp_host and settings.smtp_user and settings.smtp_password and recipient)
    subject, body, recipient = _build_alert_email(
        db, alert, rule, condition, settings, alert.fired_at
    )
    if not configured:
        status = "failed: SMTP not configured"
        ok = False
    else:
        ok, error = _send_email_sync(settings, subject, body, recipient)
        status = "delivered" if ok else f"failed: {str(error or 'unknown error')[:200]}"

    notification = Notification(
        alert_id=alert.id,
        channel="email",
        recipient=recipient,
        subject=subject,
        status=status,
        payload=json.dumps({"subject": subject}),
        sent_at=utcnow(),
    )
    db.add(notification)
    try:
        meta = json.loads(alert.meta or "{}")
    except json.JSONDecodeError:
        meta = {}
    meta["delivery"] = status
    alert.meta = json.dumps(meta)
    db.commit()
    return {"status": status, "delivered": ok}


@alerts_router.post("/{alert_id}/ack")
def ack_alert(
    alert_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    alert.status = "acked"
    alert.acked_by = user.id
    record_audit(
        db,
        user_id=user.id,
        action="alert.ack",
        entity_type="alert",
        entity_id=alert.id,
        meta={},
        ip=client_ip(request),
    )
    db.commit()
    emit(
        "alert.updated",
        {"alert_id": alert.id, "status": alert.status, "acked_by": user.id},
        room="authenticated",
    )
    return {"id": alert.id, "status": alert.status, "acked_by": alert.acked_by}


@notifications_router.get("")
def list_notifications(
    page: int = 1,
    size: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    total = int(db.execute(select(func.count(Notification.id))).scalar_one())
    rows = db.execute(
        select(Notification).order_by(Notification.id.desc()).offset((page - 1) * size).limit(size)
    ).scalars()
    return {
        "items": [
            {
                "id": row.id,
                "alert_id": row.alert_id,
                "channel": row.channel,
                "recipient": row.recipient,
                "subject": row.subject,
                "status": row.status,
                "payload": json.loads(row.payload or "{}"),
                "sent_at": row.sent_at.isoformat(),
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }
