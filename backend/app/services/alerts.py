"""Alert rules, simulated notifications and the log-volume spike detector.

Every count is a SQL count over stored logs/predictions. Notifications are
recorded, never actually sent.
"""

from __future__ import annotations

import json
import statistics
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import SEVERITIES, SEVERITY_RANK
from app.db.models import Alert, AlertRule, Log, Notification, Prediction, System, utcnow
from app.realtime import emit

CHANNEL_RECIPIENTS = {
    "email": "sre-oncall@smartlog.ai",
    "slack": "#sre-alerts",
    "pagerduty": "on-call-sre",
}


def _severity_after_floor(condition: dict[str, Any]) -> str | None:
    return condition.get("severity_min")


def _matching_count(db: Session, condition: dict[str, Any], since) -> int:
    query = (
        select(func.count(Prediction.id))
        .join(Log, Prediction.log_id == Log.id)
        .where(Log.ts >= since)
    )
    if condition.get("category"):
        query = query.where(Prediction.category == condition["category"])
    if condition.get("system"):
        query = query.join(System, Log.system_id == System.id).where(
            System.key == condition["system"]
        )
    severity_min = condition.get("severity_min")
    if severity_min in SEVERITY_RANK:
        at_least = [name for name in SEVERITIES if SEVERITY_RANK[name] >= SEVERITY_RANK[severity_min]]
        query = query.where(Prediction.severity.in_(at_least))
    return int(db.execute(query).scalar_one())


def _notify(db: Session, alert: Alert, channels: list[str], payload: dict[str, Any]) -> None:
    for channel in channels:
        notification = Notification(
            alert_id=alert.id,
            channel=channel,
            recipient=CHANNEL_RECIPIENTS.get(channel, "unknown"),
            status="simulated",
            payload=json.dumps(payload),
        )
        db.add(notification)
        db.flush()
        emit(
            "notification.sent",
            {
                "notification_id": notification.id,
                "alert_id": alert.id,
                "channel": channel,
                "recipient": notification.recipient,
                "status": "simulated",
            },
            room="authenticated",
        )


def _create_alert(
    db: Session,
    rule: AlertRule,
    *,
    message: str,
    severity: str,
    matched_count: int,
    meta: dict[str, Any],
    incident_id: int | None = None,
) -> Alert:
    alert = Alert(
        rule_id=rule.id,
        incident_id=incident_id,
        message=message,
        severity=severity,
        matched_count=matched_count,
        status="open",
        meta=json.dumps(meta),
    )
    db.add(alert)
    db.flush()
    rule.last_fired_at = utcnow()
    channels = json.loads(rule.channels or "[]")
    _notify(
        db,
        alert,
        channels,
        {
            "rule": rule.name,
            "message": message,
            "severity": severity,
            "matched_count": matched_count,
            "meta": meta,
        },
    )
    emit(
        "alert.fired",
        {
            "alert_id": alert.id,
            "rule_id": rule.id,
            "rule": rule.name,
            "message": message,
            "severity": severity,
            "matched_count": matched_count,
        },
        room="authenticated",
    )
    return alert


def _latest_matching_pair(
    pairs: list[tuple[Log, Prediction]],
    condition: dict[str, Any],
    fallback: tuple[Log, Prediction],
) -> tuple[Log, Prediction]:
    """Pick the newest batch row a rule's condition applies to."""
    severity_min = condition.get("severity_min")
    for log, prediction in reversed(pairs):
        if condition.get("category") and prediction.category != condition["category"]:
            continue
        if severity_min in SEVERITY_RANK and SEVERITY_RANK.get(prediction.severity, 0) < SEVERITY_RANK[severity_min]:
            continue
        return log, prediction
    return fallback


def evaluate_rules_batch(
    db: Session,
    pairs: list[tuple[Log, Prediction]],
    *,
    fallback: tuple[Log, Prediction] | None = None,
) -> list[Alert]:
    """Evaluate every enabled non-spike rule once for a batch of stored rows.

    The rule condition is a count over the database, so one pass after the
    batch is equivalent to a pass per row and avoids re-running the same COUNT
    query for every imported line.
    """
    if not pairs:
        return []
    fallback = fallback or pairs[-1]
    now = utcnow()
    fired: list[Alert] = []
    categories_in_batch = {prediction.category for _log, prediction in pairs}
    rules = db.execute(select(AlertRule).where(AlertRule.enabled.is_(True))).scalars().all()
    for rule in rules:
        try:
            condition = json.loads(rule.condition or "{}")
        except json.JSONDecodeError:
            continue
        if condition.get("spike"):
            continue
        # A rule about a category this batch never produced cannot have been
        # triggered by it; skip the (expensive) window count entirely.
        wanted = condition.get("category")
        if wanted and wanted not in categories_in_batch:
            continue
        window = int(condition.get("window_seconds", 300))
        since = now - timedelta(seconds=window)
        count = _matching_count(db, condition, since)
        if count < int(condition.get("count", 1)):
            continue
        if rule.last_fired_at is not None and now - rule.last_fired_at < timedelta(seconds=window):
            continue
        log, prediction = _latest_matching_pair(pairs, condition, fallback)
        severity_floor = _severity_after_floor(condition)
        severity = prediction.severity
        if severity_floor and SEVERITY_RANK.get(severity_floor, 0) > SEVERITY_RANK.get(severity, 0):
            severity = severity_floor
        message = (
            f"{count} matching logs in the last {window}s for rule '{rule.name}' "
            f"(latest {prediction.category} / {prediction.severity})."
        )
        fired.append(
            _create_alert(
                db,
                rule,
                message=message,
                severity=severity,
                matched_count=count,
                meta={
                    "window_seconds": window,
                    "log_id": log.id,
                    "prediction_id": prediction.id,
                    "category": prediction.category,
                },
            )
        )
    db.flush()
    return fired


def evaluate_rules(db: Session, log: Log, prediction: Prediction) -> list[Alert]:
    """Evaluate every enabled non-spike rule after a log is ingested."""
    return evaluate_rules_batch(db, [(log, prediction)])


def check_volume_spike(db: Session) -> Alert | None:
    """Rolling z-score on 5-minute ingest buckets over the last 30 minutes."""
    rule = db.execute(
        select(AlertRule).where(AlertRule.enabled.is_(True), AlertRule.condition.like('%"spike": true%'))
    ).scalars().first()
    if rule is None:
        rule = db.execute(
            select(AlertRule).where(AlertRule.condition.like("%spike%"))
        ).scalars().first()
    if rule is None:
        return None

    now = utcnow()
    since = now - timedelta(minutes=30)
    timestamps = [
        row[0] for row in db.execute(select(Log.ts).where(Log.ts >= since)).all()
    ]
    if len(timestamps) < 10:
        return None

    buckets = [0] * 6
    for ts in timestamps:
        index = int((now - ts).total_seconds() // 300)
        if 0 <= index < 6:
            buckets[5 - index] += 1
    history = buckets[:-1]
    latest = buckets[-1]
    if len(history) < 3 or latest < 10:
        return None
    mean = statistics.fmean(history)
    stdev = statistics.pstdev(history)
    if stdev == 0:
        z_score = float("inf") if latest > mean else 0.0
    else:
        z_score = (latest - mean) / stdev
    if z_score < 3.0:
        return None
    if rule.last_fired_at is not None and now - rule.last_fired_at < timedelta(minutes=5):
        return None

    return _create_alert(
        db,
        rule,
        message=(
            f"Ingest volume spike: {latest} logs in the latest 5-minute bucket "
            f"(mean {mean:.1f}, z={z_score:.2f})."
        ),
        severity="High",
        matched_count=latest,
        meta={"buckets": buckets, "z_score": round(z_score, 3), "mean": round(mean, 3)},
    )
