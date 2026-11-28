"""Web Import endpoints (Phase 7a): preview a public URL, optionally persist it.

The classification contract is unchanged: every extracted line goes through
``HybridPipeline.classify`` via ``app.services.ingest``, exactly like the upload
route. This module only adds fetch/extract + provenance.
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import client_ip, get_db, get_pipeline, require_role
from app.db.models import User
from app.schemas.web import (
    WebImportIn,
    WebIngestIn,
    WebIngestOut,
    WebItem,
    WebPreviewOut,
)
from app.services.alerts import evaluate_rules
from app.services.audit import record_audit
from app.services.incidents import correlate_recent
from app.services.ingest import classify_and_store, system_lookup
from app.services.web_ingest import WebFetchError, fetch_and_extract

router = APIRouter(prefix="/web", tags=["web"])

SOURCE = "web"
SERVICE = "web-import"


def _infer_level(text: str) -> str:
    # One implementation lives on the upload route; reuse it rather than fork it.
    # A fetched page is not an error report, so a line with no explicit level is
    # INFO here (Upload keeps its historical ERROR default).
    from app.api.v1.endpoints.uploads import infer_level

    return infer_level(text, default="INFO")


def _classify_all(pipeline, lines: list[str], levels: list[str]) -> list[Any]:
    return [pipeline.classify(line, level=level, explain=False) for line, level in zip(lines, levels)]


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
async def ingest(
    payload: WebIngestIn,
    request: Request,
    db: Session = Depends(get_db),
    pipeline=Depends(get_pipeline),
    user: User = Depends(require_role("admin", "analyst")),
) -> WebIngestOut:
    started = time.perf_counter()
    try:
        page, lines = await run_in_threadpool(fetch_and_extract, payload.url)
    except WebFetchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    levels = [_infer_level(line) for line in lines]
    categories: Counter[str] = Counter()
    severities: Counter[str] = Counter()
    bands: Counter[str] = Counter()
    confidences: list[float] = []
    items: list[WebItem] = []
    incidents: list[dict[str, Any]] = []
    abstained = 0
    ok = failed = 0

    if payload.persist:
        systems = system_lookup(db)
        host = (urlparse(page.url).hostname or "")[:80] or None
        for line, level in zip(lines, levels):
            try:
                result, log, prediction = classify_and_store(
                    db,
                    pipeline,
                    text=line,
                    level=level,
                    system_key=None,
                    service=SERVICE,
                    host=host,
                    source=SOURCE,
                    explain=False,
                    systems=systems,
                )
                evaluate_rules(db, log, prediction)
                ok += 1
            except Exception:  # noqa: BLE001 - one bad line must not lose the batch
                failed += 1
                continue
            categories[result.category] += 1
            severities[result.severity] += 1
            bands[result.band] += 1
            confidences.append(float(result.confidence))
            abstained += int(bool(result.abstained))
            items.append(_item(result, line, level, log.id))

        db.commit()
        try:
            created = correlate_recent(db, pipeline, since_minutes=15, min_logs=4)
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

        record_audit(
            db,
            user_id=user.id,
            action="web.ingest",
            entity_type="web_import",
            entity_id=None,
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
        results = await run_in_threadpool(_classify_all, pipeline, lines, levels)
        for line, level, result in zip(lines, levels, results):
            ok += 1
            categories[result.category] += 1
            severities[result.severity] += 1
            bands[result.band] += 1
            confidences.append(float(result.confidence))
            abstained += int(bool(result.abstained))
            items.append(_item(result, line, level, None))

    return WebIngestOut(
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
