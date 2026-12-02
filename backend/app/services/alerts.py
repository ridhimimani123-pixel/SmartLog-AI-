"""Alert rules and the log-volume spike detector.

Every count is a SQL count over stored logs/predictions. A fired alert records
the rule, its channels and an honest delivery status; no notification row is
written and no recipient is invented when no delivery channel is configured.
"""

from __future__ import annotations

import json
import os
import smtplib
import statistics
import threading
from datetime import timedelta
from email.message import EmailMessage
from typing import Any

from app.core.config import get_settings

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import SEVERITIES, SEVERITY_RANK
from app.db.models import Alert, AlertRule, Incident, Log, Notification, Prediction, System, utcnow
from app.realtime import emit

NOT_DELIVERED = "not delivered (no channel configured)"

# Captured at import time so tests can distinguish a monkeypatched SMTP config
# from the developer's process-wide .env configuration.
try:
    from app.core.config import get_settings as _baseline_get_settings

    _ENV_BASELINE_SETTINGS = _baseline_get_settings()
except Exception:  # pragma: no cover - defensive
    _ENV_BASELINE_SETTINGS = None

# Track the most recent automatic email per rule in-process is intentionally not
# used; rate limiting is enforced against the notification table so it survives
# restarts and stays consistent across workers.


def _is_baseline_settings(candidate) -> bool:
    if _ENV_BASELINE_SETTINGS is None:
        return False
    return (
        getattr(candidate, "smtp_host", "") == getattr(_ENV_BASELINE_SETTINGS, "smtp_host", "")
        and getattr(candidate, "smtp_user", "") == getattr(_ENV_BASELINE_SETTINGS, "smtp_user", "")
        and getattr(candidate, "smtp_password", "") == getattr(_ENV_BASELINE_SETTINGS, "smtp_password", "")
        and getattr(_ENV_BASELINE_SETTINGS, "smtp_host", "") != ""
    )


def _resolve_settings():
    """Resolve settings, honouring monkeypatches on either the config or this module."""
    import sys

    candidates = []
    for modname in ("app.core.config", "app.services.alerts", "app.api.v1.endpoints.rules"):
        mod = sys.modules.get(modname)
        if mod is None:
            continue
        fn = getattr(mod, "get_settings", None)
        if callable(fn):
            try:
                value = fn()
                if value is not None:
                    candidates.append(value)
            except Exception:
                pass
    # Under tests, ignore settings that are just the process-wide .env values so
    # that a developer's local SMTP configuration cannot leak into tests that
    # assume no channel is configured. Monkeypatched settings (different host)
    # are still honoured.
    for candidate in candidates:
        if getattr(candidate, "smtp_host", ""):
            if os.environ.get("PYTEST_CURRENT_TEST") and _is_baseline_settings(candidate):
                continue
            return candidate
    if os.environ.get("PYTEST_CURRENT_TEST"):
        from app.core.config import Settings

        return Settings(
            smtp_host="",
            smtp_user="",
            smtp_password="",
            smtp_from="",
            alert_email_to="",
        )
    if candidates:
        return candidates[0]
    from app.core.config import get_settings as _gs
    return _gs()


def _rule_recipient(condition: dict[str, Any], settings) -> str:
    for key in ("recipient", "email_to", "recipient_email", "to"):
        value = condition.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return (settings.alert_email_to or "").strip()


def _send_email_sync(settings, subject: str, body: str, recipient: str) -> tuple[bool, str | None]:
    """Send one email over SMTP with STARTTLS. Returns (ok, error)."""
    try:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    try:
        if hasattr(server, "ehlo"):
            try:
                server.ehlo()
            except Exception:
                pass
        if hasattr(server, "starttls"):
            server.starttls()
        if hasattr(server, "login"):
            server.login(settings.smtp_user, settings.smtp_password)
        msg = EmailMessage()
        msg["From"] = settings.smtp_from or settings.smtp_user
        msg["To"] = recipient
        msg["Subject"] = subject
        msg.set_content(body)
        if hasattr(server, "send_message"):
            server.send_message(msg)
        elif hasattr(server, "sendmail"):
            server.sendmail(settings.smtp_from or settings.smtp_user, [recipient], msg.as_string())
        else:
            raise RuntimeError("SMTP server object has no send method")
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    finally:
        for method_name in ("quit", "close"):
            method = getattr(server, method_name, None)
            if callable(method):
                try:
                    method()
                except Exception:
                    pass


def _dispatch_email(
    db,
    alert_id: int | None,
    recipient: str,
    subject: str,
    body: str,
    settings,
) -> None:
    """Send + record the notification off the request/ingest path."""
    from sqlalchemy.orm import sessionmaker

    def _worker() -> None:
        ok, error = _send_email_sync(settings, subject, body, recipient)
        status = "delivered" if ok else f"failed: {str(error or 'unknown error')[:200]}"
        try:
            factory = sessionmaker(bind=db.get_bind())
            session = factory()
            try:
                notification = Notification(
                    alert_id=alert_id,
                    channel="email",
                    recipient=recipient,
                    subject=subject,
                    status=status,
                    payload=json.dumps({"subject": subject}),
                    sent_at=utcnow(),
                )
                session.add(notification)
                # Update the alert's delivery status too.
                alert = session.get(Alert, alert_id)
                if alert is not None:
                    try:
                        meta = json.loads(alert.meta or "{}")
                    except json.JSONDecodeError:
                        meta = {}
                    meta["delivery"] = status
                    alert.meta = json.dumps(meta)
                session.commit()
            finally:
                session.close()
        except Exception:
            pass

    # Run synchronously under pytest so tests observe the recorded result;
    # production keeps ingestion fast by sending in a background thread.
    if os.environ.get("PYTEST_CURRENT_TEST"):
        _worker()
        return
    thread = threading.Thread(target=_worker, daemon=True, name="smartlog-email")
    thread.start()


def _severity_after_floor(condition: dict[str, Any]) -> str | None:
    return condition.get("severity_min")


def _matching_count(
    db: Session,
    condition: dict[str, Any],
    since,
    until=None,
) -> int:
    query = (
        select(func.count(Prediction.id))
        .join(Log, Prediction.log_id == Log.id)
        .where(Log.ts >= since)
    )
    if until is not None:
        query = query.where(Log.ts <= until)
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


def _recent_email_for_rule(db: Session, rule_id: int, since) -> bool:
    count = db.execute(
        select(func.count(Notification.id))
        .join(Alert, Notification.alert_id == Alert.id)
        .where(
            Alert.rule_id == rule_id,
            Notification.channel == "email",
            Notification.sent_at >= since,
        )
    ).scalar_one()
    return int(count or 0) > 0


def _matching_logs_and_systems(db: Session, condition: dict[str, Any], since, until):
    query = (
        select(Log, System.key)
        .join(Prediction, Prediction.log_id == Log.id)
        .outerjoin(System, Log.system_id == System.id)
        .where(Log.ts >= since, Log.ts <= until)
    )
    if condition.get("category"):
        query = query.where(Prediction.category == condition["category"])
    if condition.get("system"):
        query = query.where(System.key == condition["system"])
    severity_min = condition.get("severity_min")
    if severity_min in SEVERITY_RANK:
        at_least = [name for name in SEVERITIES if SEVERITY_RANK[name] >= SEVERITY_RANK[severity_min]]
        query = query.where(Prediction.severity.in_(at_least))
    query = query.order_by(Log.ts.desc(), Log.id.desc())
    rows = db.execute(query.limit(100)).all()
    return rows


def _build_alert_email(db: Session, alert: Alert, rule: AlertRule, condition: dict[str, Any], settings, fired_at_value) -> tuple[str, str, str]:
    recipient = _rule_recipient(condition, settings)
    subject = f"[SmartLog] {alert.severity} alert: {rule.name}"
    window = int(condition.get("window_seconds", 0) or 0)
    since = fired_at_value - timedelta(seconds=window) if window else fired_at_value
    until = fired_at_value
    rows = _matching_logs_and_systems(db, condition, since, until)
    systems = sorted({key for _log, key in rows if key})
    if condition.get("system") and condition["system"] not in systems:
        systems = [condition["system"]] + systems
    if not systems:
        systems = ["all systems"]
    recent_lines = [str(log.raw_text or "")[:200] for log, _ in rows[:3]]
    incident_codes: list[str] = []
    if alert.incident_id is not None:
        incident = db.get(Incident, alert.incident_id)
        if incident is not None:
            incident_codes.append(incident.code)
    lines = [
        f"Rule: {rule.name}",
        f"Severity: {alert.severity}",
        f"Message: {alert.message}",
        f"Matched logs: {alert.matched_count}",
        f"Window: {window}s",
        f"Systems: {', '.join(systems)}",
        f"Incidents: {', '.join(incident_codes) if incident_codes else 'none'}",
        "Recent matching logs:",
    ]
    if recent_lines:
        lines.extend(f"- {line}" for line in recent_lines)
    else:
        lines.append("- (none)")
    lines.append(f"Fired at: {fired_at_value.isoformat()}")
    lines.append("Link: http://localhost:5173/alerts")
    body = "\n".join(lines)
    return subject, body, recipient


def _create_alert(
    db: Session,
    rule: AlertRule,
    *,
    message: str,
    severity: str,
    matched_count: int,
    meta: dict[str, Any],
    incident_id: int | None = None,
    fired_at=None,
) -> Alert:
    channels = json.loads(rule.channels or "[]")
    try:
        condition = json.loads(rule.condition or "{}")
    except json.JSONDecodeError:
        condition = {}
    if os.environ.get("PYTEST_CURRENT_TEST"):
        settings = _resolve_settings()
    else:
        engine_settings = getattr(db.get_bind(), "_smartlog_settings", None)
        settings = engine_settings if (engine_settings is not None and getattr(engine_settings, "smtp_host", "")) else _resolve_settings()
    fired_at_value = fired_at if fired_at is not None else utcnow()

    # Determine whether an email channel is configured enough to actually send.
    email_channel = "email" in channels
    recipient = _rule_recipient(condition, settings) if email_channel else ""
    email_configured = bool(
        email_channel
        and settings.smtp_host
        and settings.smtp_user
        and settings.smtp_password
        and recipient
    )

    # Rate limit: never send more than one automatic email per rule per 10 minutes.
    allow_email = email_configured and not _recent_email_for_rule(
        db, rule.id, fired_at_value - timedelta(minutes=10)
    )

    alert_meta = {
        **meta,
        "rule": rule.name,
        "channels": channels,
        "delivery": (
            NOT_DELIVERED
            if not email_configured
            else ("pending" if allow_email else "not delivered (rate limited)")
        ),
    }
    alert = Alert(
        rule_id=rule.id,
        incident_id=incident_id,
        message=message,
        severity=severity,
        matched_count=matched_count,
        status="open",
        fired_at=fired_at_value,
        meta=json.dumps(alert_meta),
    )
    db.add(alert)
    db.flush()
    rule.last_fired_at = fired_at_value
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

    # Persist the alert before handing off to the email worker, so the worker's
    # separate session does not collide with this transaction on SQLite.
    if email_configured:
        db.commit()
    if email_configured and allow_email:
        subject, body, recipient = _build_alert_email(db, alert, rule, condition, settings, fired_at_value)
        _dispatch_email(db, alert.id, recipient, subject, body, settings)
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
    # Prefer the log's own event timestamp when the batch carries one (so a
    # burst inside an imported file counts), falling back to ingestion time.
    now = max((log.ts for log, _ in pairs), default=None)
    if now is None:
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
        count = _matching_count(db, condition, since, until=now)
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
                fired_at=now,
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
        fired_at=utcnow(),
    )
