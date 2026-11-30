"""Web Import endpoints (Phase 7a): preview a public URL, optionally persist it.

The classification contract is unchanged: every extracted line goes through
``HybridPipeline.classify`` via ``app.services.ingest``, exactly like the upload
route. This module only adds fetch/extract + provenance.

Ingest is a sync endpoint on purpose: classification, persistence and
correlation are blocking work, so FastAPI runs it in the threadpool instead of
blocking the event loop. Lines are classified once per distinct normalized
template and stored in one bulk transaction, then alert rules are evaluated
once for the batch.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import client_ip, get_db, get_pipeline, require_role
from app.db.models import User
from app.ml.preprocess import preprocess
from app.schemas.web import (
    WebImportIn,
    WebIngestIn,
    WebIngestOut,
    WebItem,
    WebPreviewOut,
)
from app.services.alerts import evaluate_rules_batch
from app.services.audit import record_audit
from app.services.incidents import correlate_recent
from app.services.ingest import store_results_bulk, system_lookup
from app.services.web_ingest import WebFetchError, fetch_and_extract

router = APIRouter(prefix="/web", tags=["web"])
log = logging.getLogger("smartlog.web")

SOURCE = "web"
SERVICE = "web-import"


def _infer_level(text: str) -> str:
    # One implementation lives on the upload route; reuse it rather than fork it.
    # A fetched page is not an error report, so a line with no explicit level is
    # INFO here (Upload keeps its historical ERROR default).
    from app.api.v1.endpoints.uploads import infer_level

    return infer_level(text, default="INFO")


def _classify_batch(pipeline, lines: list[str], levels: list[str]) -> tuple[list[Any], int]:
    """Classify each distinct (normalized template, level) once and map back.

    A page of near-identical log lines becomes a handful of unique templates:
    the embeddings are encoded in one batched call, only those templates run
    through the pipeline, and the per-line results are the same because the
    pipeline is deterministic for identical normalized text.
    """
    keys = [preprocess(line).normalized for line in lines]
    first_index: dict[tuple[str, str], int] = {}
    for index, (key, level) in enumerate(zip(keys, levels)):
        first_index.setdefault((key, level), index)
    templates = list(first_index.items())

    vectors = None
    if templates and hasattr(pipeline, "embedder"):
        try:
            vectors = pipeline.embedder.encode([key for (key, _level), _index in templates])
        except Exception:  # noqa: BLE001 - fall back to per-line encoding
            vectors = None

    results: dict[tuple[str, str], Any] = {}
    for position, ((key, level), index) in enumerate(templates):
        kwargs: dict[str, Any] = {"level": level, "explain": False}
        if vectors is not None:
            kwargs["vector"] = vectors[position]
        try:
            results[(key, level)] = pipeline.classify(lines[index], **kwargs)
        except Exception:  # noqa: BLE001 - one bad template must not lose the batch
            results[(key, level)] = None
    return [results[(key, level)] for key, level in zip(keys, levels)], len(templates)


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

    levels = [_infer_level(line) for line in lines]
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
    classified, template_count = _classify_batch(pipeline, lines, levels)
    timings["classify_ms"] = (time.perf_counter() - stage) * 1000
    rows = [
        (line, level, result)
        for line, level, result in zip(lines, levels, classified)
        if result is not None
    ]
    failed = len(lines) - len(rows)

    if payload.persist:
        stage = time.perf_counter()
        systems = system_lookup(db)
        host = (urlparse(page.url).hostname or "")[:80] or None
        pairs = store_results_bulk(
            db,
            [result for _line, _level, result in rows],
            raw_texts=[line for line, _level, _result in rows],
            levels=[level for _line, level, _result in rows],
            service=SERVICE,
            host=host,
            source=SOURCE,
            systems=systems,
        )
        timings["persist_ms"] = (time.perf_counter() - stage) * 1000

        for (line, level, result), (_log, _prediction) in zip(rows, pairs):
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
        timings["correlate_ms"] = (time.perf_counter() - stage) * 1000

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
        for line, level, result in rows:
            ok += 1
            categories[result.category] += 1
            severities[result.severity] += 1
            bands[result.band] += 1
            confidences.append(float(result.confidence))
            abstained += int(bool(result.abstained))
            items.append(_item(result, line, level, None))

    timings["total_ms"] = (time.perf_counter() - started) * 1000
    log.info(
        "web.ingest lines=%d templates=%d persisted=%s ok=%d failed=%d "
        "classify_ms=%.0f persist_ms=%.0f rules_ms=%.0f correlate_ms=%.0f total_ms=%.0f",
        len(lines),
        template_count,
        payload.persist,
        ok,
        failed,
        timings.get("classify_ms", 0.0),
        timings.get("persist_ms", 0.0),
        timings.get("rules_ms", 0.0),
        timings.get("correlate_ms", 0.0),
        timings.get("total_ms", 0.0),
    )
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
