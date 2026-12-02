"""Web Import endpoints (Phase 7a): preview a public URL, optionally persist it.

The classification contract is unchanged: every extracted line goes through
``HybridPipeline.classify`` via ``app.services.ingest``, exactly like the upload
route. This module only adds fetch/extract + provenance.

Ingest is a sync endpoint on purpose: classification, persistence and
correlation are blocking work, so FastAPI runs it in the threadpool instead of
blocking the event loop. Lines are classified once per distinct normalized
template, stored in one bulk transaction, stamped with one batch id, and alert
rules are evaluated once for the batch.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import client_ip, get_db, get_pipeline, require_role
from app.db.models import Incident, IncidentLog, Log, Prediction, Upload, User, utcnow
from app.ml.timestamps import parse_log_timestamp
from app.schemas.web import (
    WebImportIn,
    WebIngestIn,
    WebIngestOut,
    WebIncidentOut,
    WebItem,
    WebPreviewOut,
    WebSummary,
)
from app.services.alerts import evaluate_rules_batch
from app.services.audit import record_audit
from app.services.fields import extract_service, system_name_from_url
from app.services.incidents import correlate_recent
from app.services.ingest import classify_lines_batch, store_results_bulk, system_lookup
from app.services.web_ingest import WebFetchError, fetch_and_extract

router = APIRouter(prefix="/web", tags=["web"])
log = logging.getLogger("smartlog.web")

SOURCE = "web_import"
DUPLICATE_WINDOW_MINUTES = 10


def _infer_level(text: str) -> str | None:
    # One implementation lives on the upload route; reuse it rather than fork it.
    # A line that declares no level stays ``None`` here, same as every route.
    from app.api.v1.endpoints.uploads import infer_level

    return infer_level(text)


def web_content_hash(url: str, lines: list[str]) -> str:
    """Stable identity for double-ingest protection: source URL + line content."""
    digest = hashlib.sha256()
    digest.update(url.encode("utf-8"))
    for line in lines:
        digest.update(b"\x00")
        digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def _recent_web_duplicate(db: Session, content_hash: str) -> Upload | None:
    """The same page imported (or being imported) inside the duplicate window."""
    since = utcnow() - timedelta(minutes=DUPLICATE_WINDOW_MINUTES)
    rows = db.execute(
        select(Upload).where(Upload.created_at >= since).order_by(Upload.id.desc())
    ).scalars()
    for row in rows:
        try:
            meta = json.loads(row.summary or "{}")
        except (json.JSONDecodeError, TypeError):
            continue
        if meta.get("source") == "web" and meta.get("content_hash") == content_hash:
            return row
    return None


def _replay_batch(db: Session, batch: Upload) -> WebIngestOut:
    """Rebuild the original ingest response for an already imported page."""
    meta = json.loads(batch.summary or "{}")
    provenance = meta.get("provenance") or {}
    stored_summary = meta.get("summary") or {}
    rows = db.execute(
        select(Log, Prediction)
        .join(Prediction, Prediction.log_id == Log.id)
        .where(Log.ingest_batch_id == batch.id)
        .order_by(Log.id)
    ).all()
    items = [
        WebItem(
            log_id=row_log.id,
            raw_text=row_log.raw_text,
            level=row_log.level,
            category=row_prediction.category,
            severity=row_prediction.severity,
            confidence=round(float(row_prediction.confidence), 2),
            band=row_prediction.band,
            abstained=bool(row_prediction.abstained),
        )
        for row_log, row_prediction in rows
    ]
    linked = db.execute(
        select(Incident)
        .join(IncidentLog, IncidentLog.incident_id == Incident.id)
        .where(IncidentLog.log_id.in_([row_log.id for row_log, _ in rows]))
        .distinct()
    ).scalars().all()
    return WebIngestOut(
        batch_id=batch.id,
        url=provenance.get("url") or batch.filename,
        requested_url=provenance.get("requested_url") or batch.filename,
        fetched_at=provenance.get("fetched_at") or batch.created_at,
        content_type=provenance.get("content_type") or "unknown",
        robots_allowed=bool(provenance.get("robots_allowed", True)),
        line_count=batch.rows_total,
        rows_total=batch.rows_total,
        rows_ok=batch.rows_ok,
        rows_failed=batch.rows_failed,
        persisted=True,
        summary=WebSummary(
            categories=stored_summary.get("categories", {}),
            severities=stored_summary.get("severities", {}),
            bands=stored_summary.get("bands", {}),
            abstained=stored_summary.get("abstained", 0),
            avg_confidence=stored_summary.get("avg_confidence", 0.0),
            duration_seconds=stored_summary.get("duration_seconds", 0.0),
        ),
        abstained=stored_summary.get("abstained", 0),
        incidents=[
            WebIncidentOut(
                id=incident.id,
                code=incident.code,
                title=incident.title,
                severity=incident.severity,
                category=incident.category,
                log_count=incident.log_count,
            )
            for incident in linked
        ],
        items=items,
    )


def _item(result: Any, raw_text: str, level: str, log_id: int | None) -> WebItem:
    return WebItem(
        log_id=log_id,
        raw_text=raw_text,
        level=level,
        category=result.category,
        severity=result.severity,
        confidence=round(float(result.confidence), 2),
        band=result.band,
        abstained=bool(result.abstained),
    )


@router.post("/preview", response_model=WebPreviewOut)
async def preview(
    payload: WebImportIn,
    _: User = Depends(require_role("admin", "analyst")),
) -> WebPreviewOut:
    try:
        page, lines = await run_in_threadpool(fetch_and_extract, payload.url)
    except WebFetchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return WebPreviewOut(
        url=page.url,
        requested_url=page.requested_url,
        fetched_at=page.fetched_at,
        content_type=page.content_type,
        robots_allowed=page.robots_allowed,
        line_count=len(lines),
        lines=lines,
    )


@router.post("/ingest", response_model=WebIngestOut)
def ingest(
    payload: WebIngestIn,
    request: Request,
    db: Session = Depends(get_db),
    pipeline=Depends(get_pipeline),
    user: User = Depends(require_role("admin", "analyst")),
) -> WebIngestOut:
    started = time.perf_counter()
    try:
        page, lines = fetch_and_extract(payload.url)
    except WebFetchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    content_hash = web_content_hash(page.url, lines)
    batch_id: int | None = None
    if payload.persist:
        duplicate = _recent_web_duplicate(db, content_hash)
        if duplicate is not None:
            if duplicate.status in ("queued", "running"):
                raise HTTPException(
                    status_code=409,
                    detail="An identical import for this URL is already running.",
                )
            return _replay_batch(db, duplicate)

    levels = [_infer_level(line) for line in lines]
    timestamps = [parse_log_timestamp(line) for line in lines]
    categories: Counter[str] = Counter()
    severities: Counter[str] = Counter()
    bands: Counter[str] = Counter()
    confidences: list[float] = []
    items: list[WebItem] = []
    incidents: list[dict[str, Any]] = []
    abstained = 0
    ok = failed = 0
    timings: dict[str, float] = {}

    stage = time.perf_counter()
    settings = request.app.state.settings
    classified, template_count = classify_lines_batch(
        pipeline,
        lines,
        levels,
        dbscan_eps=settings.dbscan_eps,
        dbscan_min_samples=settings.dbscan_min_samples,
    )
    timings["classify_ms"] = (time.perf_counter() - stage) * 1000
    rows = [
        (line, level, timestamp, result)
        for line, level, timestamp, result in zip(lines, levels, timestamps, classified)
        if result is not None
    ]
    failed = len(lines) - len(rows)

    if payload.persist:
        batch = Upload(
            user_id=user.id,
            filename=page.url[:255],
            size_bytes=0,
            rows_total=len(lines),
            status="running",
        )
        batch.summary = json.dumps(
            {
                "source": "web",
                "content_hash": content_hash,
                "provenance": {
                    "url": page.url,
                    "requested_url": page.requested_url,
                    "fetched_at": page.fetched_at.isoformat(),
                    "content_type": page.content_type,
                    "robots_allowed": page.robots_allowed,
                },
            }
        )
        db.add(batch)
        db.flush()
        batch_id = batch.id
        db.commit()

        stage = time.perf_counter()
        systems = system_lookup(db)
        parsed = urlparse(page.url)
        host = (parsed.hostname or "")[:80] or None
        # The system is the page's file name (e.g. ``Linux_2k``), not its host.
        system_name = system_name_from_url(page.url)
        pairs = store_results_bulk(
            db,
            [result for _line, _level, _ts, result in rows],
            raw_texts=[line for line, _level, _ts, _result in rows],
            levels=[level for _line, level, _ts, _result in rows],
            timestamps=[timestamp for _line, _level, timestamp, _result in rows],
            service=system_name,
            services=[
                extract_service(line) or system_name
                for line, _level, _ts, _result in rows
            ],
            host=host,
            source=SOURCE,
            upload_id=batch.id,
            systems=systems,
            system_key=system_name,
            system_name=system_name,
        )
        timings["persist_ms"] = (time.perf_counter() - stage) * 1000

        for (line, level, _ts, result), (_log, _prediction) in zip(rows, pairs):
            ok += 1
            categories[result.category] += 1
            severities[result.severity] += 1
            bands[result.band] += 1
            confidences.append(float(result.confidence))
            abstained += int(bool(result.abstained))
            items.append(_item(result, line, level, _log.id))

        stage = time.perf_counter()
        evaluate_rules_batch(db, pairs)
        db.commit()
        timings["rules_ms"] = (time.perf_counter() - stage) * 1000

        stage = time.perf_counter()
        try:
            created = correlate_recent(
                db,
                pipeline,
                since_minutes=15,
                min_logs=4,
                batch_id=batch.id,
                origin="web-import",
            )
            db.commit()
            incidents = [
                {
                    "id": incident.id,
                    "code": incident.code,
                    "title": incident.title,
                    "severity": incident.severity,
                    "category": incident.category,
                    "log_count": incident.log_count,
                }
                for incident in created
            ]
        except Exception:  # noqa: BLE001 - correlation must not fail the import
            db.rollback()
        timings["correlate_ms"] = (time.perf_counter() - stage) * 1000

        batch.rows_ok = ok
        batch.rows_failed = failed
        batch.status = "done" if failed == 0 else "failed"
        batch.finished_at = utcnow()
        batch.summary = json.dumps(
            {
                "source": "web",
                "content_hash": content_hash,
                "provenance": {
                    "url": page.url,
                    "requested_url": page.requested_url,
                    "fetched_at": page.fetched_at.isoformat(),
                    "content_type": page.content_type,
                    "robots_allowed": page.robots_allowed,
                },
                "summary": {
                    "categories": dict(categories),
                    "severities": dict(severities),
                    "bands": dict(bands),
                    "abstained": abstained,
                    "avg_confidence": round(sum(confidences) / len(confidences), 2)
                    if confidences
                    else 0.0,
                    "duration_seconds": round(time.perf_counter() - started, 2),
                },
            }
        )

        record_audit(
            db,
            user_id=user.id,
            action="web.ingest",
            entity_type="web_import",
            entity_id=str(batch.id),
            meta={
                "url": page.url,
                "fetched_at": page.fetched_at.isoformat(),
                "content_type": page.content_type,
                "robots_allowed": page.robots_allowed,
                "lines": len(lines),
                "persisted": True,
            },
            ip=client_ip(request),
        )
        db.commit()
    else:
        for line, level, _ts, result in rows:
            ok += 1
            categories[result.category] += 1
            severities[result.severity] += 1
            bands[result.band] += 1
            confidences.append(float(result.confidence))
            abstained += int(bool(result.abstained))
            items.append(_item(result, line, level, None))

    timings["total_ms"] = (time.perf_counter() - started) * 1000
    log.info(
        "web.ingest lines=%d templates=%d persisted=%s ok=%d failed=%d batch_id=%s "
        "classify_ms=%.0f persist_ms=%.0f rules_ms=%.0f correlate_ms=%.0f total_ms=%.0f",
        len(lines),
        template_count,
        payload.persist,
        ok,
        failed,
        batch_id,
        timings.get("classify_ms", 0.0),
        timings.get("persist_ms", 0.0),
        timings.get("rules_ms", 0.0),
        timings.get("correlate_ms", 0.0),
        timings.get("total_ms", 0.0),
    )
    return WebIngestOut(
        batch_id=batch_id,
        url=page.url,
        requested_url=page.requested_url,
        fetched_at=page.fetched_at,
        content_type=page.content_type,
        robots_allowed=page.robots_allowed,
        line_count=len(lines),
        rows_total=len(lines),
        rows_ok=ok,
        rows_failed=failed,
        persisted=payload.persist,
        summary={
            "categories": dict(categories),
            "severities": dict(severities),
            "bands": dict(bands),
            "abstained": abstained,
            "avg_confidence": round(sum(confidences) / len(confidences), 2) if confidences else 0.0,
            "duration_seconds": round(time.perf_counter() - started, 2),
        },
        abstained=abstained,
        incidents=incidents,
        items=items,
    )
