from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import Integer, case, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, get_settings
from app.core.config import Settings
from app.db.models import Alert, Incident, Log, Prediction, System, User, utcnow
from app.services.llm import get_provider
from app.services.pdf import daily_pdf as render_daily_pdf

router = APIRouter(prefix="/analytics", tags=["analytics"])

#: Bucket widths accepted by ``/timeseries``. ``1h`` is the default and keeps the
#: original hourly payload for clients that do not pass ``bucket``.
BUCKET_SECONDS = {"15m": 15 * 60, "1h": 60 * 60, "1d": 24 * 60 * 60}


def _bucket_label(slot: int, bucket: str) -> str:
    """Render a slot index back to the naive-UTC timestamp the frontend parses."""
    started = datetime.fromtimestamp(slot * BUCKET_SECONDS[bucket], tz=timezone.utc)
    if bucket == "1d":
        return started.strftime("%Y-%m-%dT00:00:00")
    return started.strftime("%Y-%m-%dT%H:%M:00")


@router.get("/overview")
def overview(
    hours: int = Query(24, ge=1, le=24 * 30),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    """Activity in the last ``hours``, by classification time.

    ``Log.ts`` is the timestamp parsed out of the log line, which is often months
    or years before the import. The dashboard reports how much work the system
    did in the selected range, so window filters use ``Log.created_at`` (when the
    line was classified). Event timestamps stay on the log and drive incident
    windows, so historical data is never rewritten to "now".
    """
    since = utcnow() - timedelta(hours=hours)
    total_logs = int(db.execute(select(func.count(Log.id))).scalar_one())
    window = Log.created_at >= since
    window_logs = int(db.execute(select(func.count(Log.id)).where(window)).scalar_one())
    confidence_row = db.execute(
        select(
            func.avg(Prediction.confidence),
            func.count(Prediction.id),
            func.sum(case((Prediction.abstained.is_(True), 1), else_=0)),
        )
        .join(Log, Prediction.log_id == Log.id)
        .where(window)
    ).one()
    window_predictions = int(confidence_row[1] or 0)
    window_abstained = int(confidence_row[2] or 0)
    bands = {
        band: int(count)
        for band, count in db.execute(
            select(Prediction.band, func.count(Prediction.id))
            .join(Log, Prediction.log_id == Log.id)
            .where(window)
            .group_by(Prediction.band)
        ).all()
    }
    incidents_total = int(db.execute(select(func.count(Incident.id))).scalar_one())
    incidents_open = int(
        db.execute(select(func.count(Incident.id)).where(Incident.status != "resolved")).scalar_one()
    )
    alerts_open = int(
        db.execute(select(func.count(Alert.id)).where(Alert.status == "open")).scalar_one()
    )
    categories = db.execute(
        select(Prediction.category, func.count(Prediction.id))
        .join(Log, Prediction.log_id == Log.id)
        .where(window)
        .group_by(Prediction.category)
        .order_by(func.count(Prediction.id).desc())
    ).all()
    return {
        "window_hours": hours,
        "total_logs": total_logs,
        "logs_in_window": window_logs,
        "avg_confidence": round(float(confidence_row[0] or 0.0), 2),
        "abstain_rate": round(window_abstained / window_predictions, 4)
        if window_predictions
        else 0.0,
        "bands": {band: bands.get(band, 0) for band in ("high", "medium", "low")},
        "incidents_total": incidents_total,
        "incidents_open": incidents_open,
        "alerts_open": alerts_open,
        "total_predictions": window_predictions,
        "categories": {category: int(count) for category, count in categories},
    }


@router.get("/timeseries")
def timeseries(
    hours: int = Query(24, ge=1, le=24 * 30),
    bucket: Literal["15m", "1h", "1d"] = Query("1h"),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    """Classification volume in ``hours``, grouped into ``bucket``-wide slots.

    Only slots that contain logs are returned: the series is never padded, so the
    counts always sum to the window's log count. ``1h`` is the default and keeps
    the original hourly buckets for callers that do not pass ``bucket``.
    """
    since = utcnow() - timedelta(hours=hours)
    seconds = BUCKET_SECONDS[bucket]
    # strftime('%s') is epoch seconds in UTC, so integer-dividing it by the slot
    # width groups rows the same way for every bucket size.
    epoch = func.cast(func.strftime("%s", Log.created_at), Integer)
    slot = func.cast(epoch / seconds, Integer).label("slot")
    rows = db.execute(
        select(
            slot,
            func.count(Log.id),
            func.avg(Prediction.confidence),
            func.sum(case((Prediction.severity == "Critical", 1), else_=0)),
        )
        .join(Prediction, Prediction.log_id == Log.id)
        .where(Log.created_at >= since)
        .group_by("slot")
        .order_by("slot")
    ).all()
    return {
        "hours": hours,
        "bucket": bucket,
        "points": [
            {
                "bucket": _bucket_label(int(row[0]), bucket),
                "count": int(row[1]),
                "avg_confidence": round(float(row[2] or 0.0), 2),
                "critical": int(row[3] or 0),
            }
            for row in rows
        ],
    }


@router.get("/heatmap")
def heatmap(
    days: int = Query(7, ge=1, le=30),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    since = utcnow() - timedelta(days=days)
    hour = func.strftime("%H", Log.created_at)
    rows = db.execute(
        select(System.key, hour.label("hour"), func.count(Log.id))
        .join(System, Log.system_id == System.id)
        .where(Log.created_at >= since)
        .group_by(System.key, "hour")
        .order_by(System.key, "hour")
    ).all()
    cells = [{"system": key, "hour": int(hour_value), "count": int(count)} for key, hour_value, count in rows]
    return {"days": days, "cells": cells, "max_count": max((cell["count"] for cell in cells), default=0)}


@router.get("/daily.pdf")
def daily_report(
    hours: int = Query(24, ge=1, le=24 * 30),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    since = utcnow() - timedelta(hours=hours)
    overview_payload = overview(hours=hours, db=db, _=user)
    category_payload = categories(hours=hours, db=db, _=user)
    severity_payload = severity(hours=hours, db=db, _=user)

    # The overview already scopes confidence, abstain and bands to this window by
    # classification time, so the report and the dashboard read the same numbers.
    incidents_in_window = int(
        db.execute(
            select(func.count(Incident.id)).where(Incident.created_at >= since)
        ).scalar_one()
    )
    incidents = db.execute(
        select(Incident)
        .where(Incident.created_at >= since)
        .order_by(Incident.log_count.desc())
        .limit(10)
    ).scalars()
    pdf = render_daily_pdf(
        overview_payload,
        category_payload["items"],
        severity_payload["items"],
        hours=hours,
        top_incidents=[
            {
                "code": incident.code,
                "title": incident.title,
                "severity": incident.severity,
                "status": incident.status,
                "log_count": incident.log_count,
            }
            for incident in incidents
        ],
        generated_at=utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
        incidents_in_window=incidents_in_window,
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="smartlog-daily-{hours}h.pdf"'},
    )


@router.get("/categories")
def categories(
    hours: int = Query(24 * 7, ge=1, le=24 * 30),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    since = utcnow() - timedelta(hours=hours)
    rows = db.execute(
        select(
            Prediction.category,
            func.count(Prediction.id),
            func.avg(Prediction.confidence),
            func.sum(case((Prediction.abstained.is_(True), 1), else_=0)),
        )
        .join(Log, Prediction.log_id == Log.id)
        .where(Log.created_at >= since)
        .group_by(Prediction.category)
        .order_by(func.count(Prediction.id).desc())
    ).all()
    return {
        "hours": hours,
        "items": [
            {
                "category": category,
                "count": int(count),
                "avg_confidence": round(float(avg or 0.0), 2),
                "abstained": int(abstained or 0),
            }
            for category, count, avg, abstained in rows
        ],
    }


@router.get("/severity")
def severity(
    hours: int = Query(24 * 7, ge=1, le=24 * 30),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    since = utcnow() - timedelta(hours=hours)
    rows = db.execute(
        select(Prediction.severity, func.count(Prediction.id))
        .join(Log, Prediction.log_id == Log.id)
        .where(Log.created_at >= since)
        .group_by(Prediction.severity)
    ).all()
    counts = {severity_name: int(count) for severity_name, count in rows}
    return {
        "hours": hours,
        "items": [
            {"severity": name, "count": counts.get(name, 0)}
            for name in ("Low", "Medium", "High", "Critical")
        ],
    }


@router.get("/pipeline-stages")
def pipeline_stages(
    hours: int = Query(24 * 7, ge=1, le=24 * 30),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: User = Depends(get_current_user),
) -> dict:
    since = utcnow() - timedelta(hours=hours)
    rows = db.execute(
        select(Prediction.stage_used, func.count(Prediction.id))
        .join(Log, Prediction.log_id == Log.id)
        .where(Log.created_at >= since)
        .group_by(Prediction.stage_used)
    ).all()
    counts = {stage: int(count) for stage, count in rows}
    return {
        "hours": hours,
        # Every stage is always listed, including the ones with no rows in range.
        "items": [{"stage": stage, "count": counts.get(stage, 0)} for stage in ("rule", "model", "llm", "abstain", "dbscan")],
        # ``llm`` can only count rows when a provider is configured; the chart
        # says so instead of rendering the stage as broken.
        "llm_configured": get_provider(settings) is not None,
    }


@router.get("/latency")
def latency(
    limit: int = Query(5000, ge=100, le=20000),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    values = [
        float(row[0])
        for row in db.execute(
            select(Prediction.latency_ms).order_by(Prediction.id.desc()).limit(limit)
        ).all()
    ]
    values.sort()

    def percentile(fraction: float) -> float:
        if not values:
            return 0.0
        index = min(len(values) - 1, int(round(fraction * (len(values) - 1))))
        return round(values[index], 3)

    return {
        "samples": len(values),
        "p50": percentile(0.5),
        "p90": percentile(0.9),
        "p95": percentile(0.95),
        "p99": percentile(0.99),
        "mean": round(sum(values) / len(values), 3) if values else 0.0,
        "max": round(values[-1], 3) if values else 0.0,
    }
