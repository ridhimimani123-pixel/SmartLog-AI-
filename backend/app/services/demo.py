"""Scripted Demo Mode: a fixed scenario driven through the real pipeline.

Every log is classified by ``HybridPipeline`` via ``classify_and_store`` exactly
like ingestion does, rules are evaluated by the real alert engine, and incidents
come from the real correlation service. The runner only decides *which* log text
is sent and when; it never invents a label, count or alert.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from starlette.concurrency import run_in_threadpool

from app.db.models import (
    Alert,
    AlertRule,
    Incident,
    IncidentComment,
    IncidentLog,
    Log,
    Notification,
    Prediction,
    utcnow,
)
from app.realtime import emit
from app.services.alerts import evaluate_rules
from app.services.incidents import correlate_recent
from app.services.ingest import classify_and_store, system_lookup

__all__ = ["DemoState", "DemoStep", "start", "stop", "status", "reset", "STEP_DEFS"]

SOURCE = "demo"
DEMO_RULE_NAME = "Demo · attack burst"
STEP_DELAY_SECONDS = 2.2

STEP_DEFS: tuple[tuple[str, str, str], ...] = (
    ("normal", "Normal traffic", "Five routine logs are classified by the real pipeline."),
    ("attack", "Attack burst", "A repeated security signature is ingested across one service."),
    ("unseen", "Unseen anomaly", "A novel failure family the model was never trained on."),
    ("alert", "Alert fires", "The rule engine crosses its threshold on real stored logs."),
    ("resolve", "Analyst resolves", "Correlation creates an incident; the alert is acknowledged and the incident resolved."),
)

#: A novel CDN cache-poisoning line; it must be classified by the live pipeline.
UNSEEN_LINE = (
    "cdn edge served a poisoned cache entry for the payroll portal asset bundle"
)


@dataclass
class DemoStep:
    key: str
    label: str
    description: str
    status: str = "pending"  # pending | running | done | failed | stopped
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "status": self.status,
            "detail": self.detail,
        }


@dataclass
class DemoState:
    task: asyncio.Task | None = None
    running: bool = False
    user_id: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    current: int = 0
    steps: list[DemoStep] = field(default_factory=lambda: [DemoStep(*item) for item in STEP_DEFS])
    error: str | None = None
    stopped: bool = False
    logs_written: int = 0
    alert_id: int | None = None
    incident_id: int | None = None
    unseen_category: str | None = None


def _fresh_steps() -> list[DemoStep]:
    return [DemoStep(*item) for item in STEP_DEFS]


def _emit_step(state: DemoState) -> None:
    index = min(state.current, len(state.steps) - 1)
    step = state.steps[index]
    emit(
        "demo.step",
        {
            "index": index,
            "key": step.key,
            "label": step.label,
            "status": step.status,
            "detail": step.detail,
            "running": state.running,
            "logs_written": state.logs_written,
            "alert_id": state.alert_id,
            "incident_id": state.incident_id,
            "steps": [item.to_dict() for item in state.steps],
        },
        room="authenticated",
    )


def _mark(state: DemoState, index: int, status: str, detail: str) -> None:
    state.current = index
    state.steps[index].status = status
    state.steps[index].detail = detail
    _emit_step(state)


def _ensure_rule(db, user_id: int | None) -> AlertRule:
    rule = db.execute(select(AlertRule).where(AlertRule.name == DEMO_RULE_NAME)).scalars().first()
    if rule is None:
        rule = AlertRule(
            name=DEMO_RULE_NAME,
            description="Demo Mode scenario: more than 5 security_alert logs in 2 minutes.",
            enabled=True,
            condition=json.dumps(
                {
                    "category": "security_alert",
                    "count": 5,
                    "window_seconds": 120,
                    "severity_min": "High",
                }
            ),
            channels=json.dumps(["email", "slack", "pagerduty"]),
            created_by=user_id,
        )
        db.add(rule)
        db.flush()
    else:
        rule.enabled = True
    return rule


def _ingest_one(app, *, text: str, level: str, system_key: str | None, service: str, host: str | None) -> tuple[str, float, bool, int]:
    session = app.state.sessionmaker()
    try:
        systems = system_lookup(session)
        result, log, prediction = classify_and_store(
            session,
            app.state.pipeline,
            text=text,
            level=level,
            system_key=system_key,
            service=service,
            host=host,
            source=SOURCE,
            systems=systems,
            explain=False,
        )
        evaluate_rules(session, log, prediction)
        session.commit()
        return result.category, float(result.confidence), bool(result.abstained), log.id
    finally:
        session.close()


def _build_log(app, category: str, *, system: str | None = None) -> dict[str, Any]:
    from app.services.simulator import build_log

    rng: random.Random = app.state.simulator_rng
    return build_log(rng, category, system=system)


def _step_normal(app) -> tuple[str, int]:
    written = 0
    detail: list[str] = []
    for category in ("user_action", "api_failure", "login_failure", "workflow_error", "user_action"):
        payload = _build_log(app, category)
        label, confidence, abstained, _ = _ingest_one(
            app,
            text=payload["text"],
            level=payload["level"],
            system_key=payload["system"],
            service=payload["service"],
            host=payload["host"],
        )
        written += 1
        detail.append(f"{label} {confidence:.0f}%" + (" (abstained)" if abstained else ""))
    return f"{written} logs classified: " + ", ".join(detail), written


def _step_attack(app) -> tuple[str, dict[str, Any], int]:
    payload = _build_log(app, "security_alert")
    written = 0
    label = "unknown_anomaly"
    for _ in range(4):
        label, confidence, _, _ = _ingest_one(
            app,
            text=payload["text"],
            level=payload["level"],
            system_key=payload["system"],
            service=payload["service"],
            host=payload["host"],
        )
        written += 1
    return (
        f"{written} repeated attack logs on {payload['service']} ({payload['system']}) "
        f"classified as {label}",
        payload,
        written,
    )


def _step_unseen(app) -> tuple[str, str, int]:
    label, confidence, abstained, _ = _ingest_one(
        app,
        text=UNSEEN_LINE,
        level="ERROR",
        system_key="cloud",
        service="cdn-edge",
        host="edge-01",
    )
    state_text = "abstained (unknown_anomaly)" if abstained else f"labelled {label}"
    return f"Novel CDN poisoning line: {state_text} at {confidence:.1f}% confidence", label, 1


def _step_alert(app, payload: dict[str, Any]) -> tuple[str, int | None, int]:
    written = 0
    for _ in range(4):
        _ingest_one(
            app,
            text=payload["text"],
            level=payload["level"],
            system_key=payload["system"],
            service=payload["service"],
            host=payload["host"],
        )
        written += 1
    session = app.state.sessionmaker()
    try:
        rule = session.execute(
            select(AlertRule).where(AlertRule.name == DEMO_RULE_NAME)
        ).scalars().first()
        alert = None
        if rule is not None:
            alert = session.execute(
                select(Alert).where(Alert.rule_id == rule.id).order_by(Alert.id.desc())
            ).scalars().first()
        if alert is None:
            return (
                f"{written} more logs ingested, but the rule did not fire (insufficient matches in the window).",
                None,
                written,
            )
        return (
            f"Rule '{DEMO_RULE_NAME}' fired: alert #{alert.id} ({alert.severity}, "
            f"{alert.matched_count} matching logs).",
            alert.id,
            written,
        )
    finally:
        session.close()


def _step_resolve(app, user_id: int | None, alert_id: int | None) -> tuple[str, int | None]:
    session = app.state.sessionmaker()
    try:
        incidents = correlate_recent(session, app.state.pipeline, since_minutes=15, min_logs=4)
        session.commit()
        incident = None
        if incidents:
            incident = max(incidents, key=lambda item: item.log_count)
        alert = session.get(Alert, alert_id) if alert_id else None
        if alert is not None:
            alert.status = "acked"
            alert.acked_by = user_id
            if incident is not None:
                alert.incident_id = incident.id
        if incident is not None:
            incident.status = "resolved"
            incident.resolved_at = utcnow()
            incident.updated_at = utcnow()
        session.commit()
        if incident is None:
            return (
                "No incident was created: the burst did not meet the correlation minimum. "
                "The alert was still acknowledged." if alert is not None else
                "No incident and no alert were available to resolve.",
                None,
            )
        return (
            f"Incident {incident.code} created from {incident.log_count} correlated logs; "
            f"alert acknowledged and incident resolved.",
            incident.id,
        )
    finally:
        session.close()


async def _run(app) -> None:
    state: DemoState = app.state.demo
    try:
        for index, (key, _label, _description) in enumerate(STEP_DEFS):
            if state.stopped:
                _mark(state, index, "stopped", "Stopped before this step ran.")
                continue
            _mark(state, index, "running", "Running…")
            if key == "normal":
                detail, written = await run_in_threadpool(_step_normal, app)
                state.logs_written += written
                _mark(state, index, "done", detail)
            elif key == "attack":
                detail, _payload, written = await run_in_threadpool(_step_attack, app)
                state.logs_written += written
                state.attack_payload = _payload  # type: ignore[attr-defined]
                _mark(state, index, "done", detail)
            elif key == "unseen":
                detail, label, written = await run_in_threadpool(_step_unseen, app)
                state.logs_written += written
                state.unseen_category = label
                _mark(state, index, "done", detail)
            elif key == "alert":
                payload = getattr(state, "attack_payload", None)
                if payload is None:
                    _mark(state, index, "failed", "The attack burst step did not produce a payload.")
                else:
                    detail, alert_id, written = await run_in_threadpool(_step_alert, app, payload)
                    state.logs_written += written
                    state.alert_id = alert_id
                    _mark(state, index, "done" if alert_id is not None else "failed", detail)
            elif key == "resolve":
                detail, incident_id = await run_in_threadpool(
                    _step_resolve, app, state.user_id, state.alert_id
                )
                state.incident_id = incident_id
                _mark(state, index, "done" if incident_id is not None else "failed", detail)
            if index < len(STEP_DEFS) - 1:
                await asyncio.sleep(STEP_DELAY_SECONDS)
        state.running = False
        state.finished_at = utcnow()
        state.current = len(STEP_DEFS) - 1
        _emit_step(state)
    except asyncio.CancelledError:
        state.running = False
        state.finished_at = utcnow()
        raise
    except Exception as exc:  # noqa: BLE001 - a demo must fail visibly, not silently
        state.running = False
        state.error = str(exc)
        state.finished_at = utcnow()
        if state.steps:
            state.steps[min(state.current, len(state.steps) - 1)].status = "failed"
        _emit_step(state)


async def start(app, user_id: int | None) -> DemoState:
    state: DemoState = app.state.demo
    if state.running:
        return state
    if app.state.simulator.running:
        raise RuntimeError("stop the live simulator before starting Demo Mode")
    session = app.state.sessionmaker()
    try:
        _ensure_rule(session, user_id)
        session.commit()
    finally:
        session.close()
    state.running = True
    state.stopped = False
    state.error = None
    state.user_id = user_id
    state.started_at = utcnow()
    state.finished_at = None
    state.current = 0
    state.steps = _fresh_steps()
    state.logs_written = 0
    state.alert_id = None
    state.incident_id = None
    state.unseen_category = None
    if hasattr(state, "attack_payload"):
        delattr(state, "attack_payload")
    state.task = asyncio.create_task(_run(app))
    emit(
        "demo.step",
        {
            "index": 0,
            "key": STEP_DEFS[0][0],
            "label": STEP_DEFS[0][1],
            "status": "running",
            "detail": "Starting the scripted scenario…",
            "running": True,
            "steps": [item.to_dict() for item in state.steps],
        },
        room="authenticated",
    )
    return state


async def stop(app) -> DemoState:
    state: DemoState = app.state.demo
    state.stopped = True
    state.running = False
    if state.task is not None:
        state.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await state.task
        state.task = None
    state.finished_at = utcnow()
    _emit_step(state)
    return state


def status(app) -> dict[str, Any]:
    state: DemoState = app.state.demo
    return {
        "running": state.running,
        "stopped": state.stopped,
        "error": state.error,
        "started_at": state.started_at.isoformat() if state.started_at else None,
        "finished_at": state.finished_at.isoformat() if state.finished_at else None,
        "current": state.current,
        "logs_written": state.logs_written,
        "alert_id": state.alert_id,
        "incident_id": state.incident_id,
        "unseen_category": state.unseen_category,
        "steps": [item.to_dict() for item in state.steps],
        "delay_seconds": STEP_DELAY_SECONDS,
    }


def reset(app) -> dict[str, int]:
    """Delete exactly the data Demo Mode created. Admin-only at the route level."""
    state: DemoState = app.state.demo
    if state.running:
        raise RuntimeError("stop Demo Mode before resetting its data")
    session = app.state.sessionmaker()
    try:
        log_ids = [
            int(row)
            for row in session.execute(select(Log.id).where(Log.source == SOURCE)).scalars()
        ]
        rule = session.execute(
            select(AlertRule).where(AlertRule.name == DEMO_RULE_NAME)
        ).scalars().first()
        alert_ids: list[int] = []
        if rule is not None:
            alert_ids = [
                int(row)
                for row in session.execute(
                    select(Alert.id).where(Alert.rule_id == rule.id)
                ).scalars()
            ]
        incident_ids: set[int] = set()
        if log_ids:
            incident_ids = {
                int(row)
                for row in session.execute(
                    select(IncidentLog.incident_id).where(IncidentLog.log_id.in_(log_ids))
                ).scalars()
            }

        notifications = 0
        alerts = 0
        if alert_ids:
            notifications = session.execute(
                delete(Notification).where(Notification.alert_id.in_(alert_ids))
            ).rowcount or 0
            alerts = session.execute(delete(Alert).where(Alert.id.in_(alert_ids))).rowcount or 0
        predictions = (
            session.execute(delete(Prediction).where(Prediction.log_id.in_(log_ids))).rowcount
            if log_ids else 0
        )
        links = (
            session.execute(delete(IncidentLog).where(IncidentLog.log_id.in_(log_ids))).rowcount
            if log_ids else 0
        )
        logs = session.execute(delete(Log).where(Log.source == SOURCE)).rowcount or 0

        incidents = 0
        for incident_id in incident_ids:
            remaining = int(
                session.execute(
                    select(func.count(IncidentLog.log_id)).where(
                        IncidentLog.incident_id == incident_id
                    )
                ).scalar_one()
            )
            if remaining:
                continue
            session.execute(
                update(Alert)
                .where(Alert.incident_id == incident_id)
                .values(incident_id=None)
            )
            session.execute(delete(IncidentComment).where(IncidentComment.incident_id == incident_id))
            session.execute(delete(Incident).where(Incident.id == incident_id))
            incidents += 1

        rules = 0
        if rule is not None:
            session.execute(delete(AlertRule).where(AlertRule.id == rule.id))
            rules = 1
        session.commit()

        state.steps = _fresh_steps()
        state.current = 0
        state.started_at = None
        state.finished_at = None
        state.error = None
        state.logs_written = 0
        state.alert_id = None
        state.incident_id = None
        state.stopped = False
        emit("demo.reset", {"logs": logs, "incidents": incidents}, room="authenticated")
        return {
            "logs": int(logs),
            "predictions": int(predictions),
            "incident_links": int(links),
            "incidents": int(incidents),
            "alerts": int(alerts),
            "notifications": int(notifications),
            "rules": int(rules),
        }
    finally:
        session.close()
