from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import re
import time
from collections import Counter
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import client_ip, get_current_user, get_db, require_role
from app.db.models import Feedback, Log, Prediction, Upload, User, utcnow
from app.ml.timestamps import parse_log_timestamp
from app.realtime import emit
from app.services.alerts import evaluate_rules_batch
from app.services.audit import record_audit
from app.services.incidents import correlate_recent
from app.services.ingest import classify_lines_batch, store_results_bulk, system_lookup

router = APIRouter(prefix="/uploads", tags=["uploads"])
log = logging.getLogger("smartlog.uploads")

DUPLICATE_WINDOW_MINUTES = 10
#: syslog/notice/etc. words a line can start with, mapped onto the four levels.
LEVEL_PATTERN = re.compile(
    r"\b(NOTICE|INFO|WARN(?:ING)?|ERROR|ERR|CRITICAL|CRIT|FATAL|ALERT|EMERG(?:ENCY)?|"
    r"SEVERE|DEBUG|TRACE)\b",
    re.IGNORECASE,
)
LEVEL_ALIASES = {
    "WARNING": "WARN",
    "ERR": "ERROR",
    "SEVERE": "ERROR",
    "CRIT": "CRITICAL",
    "FATAL": "CRITICAL",
    "ALERT": "CRITICAL",
    "EMERG": "CRITICAL",
    "EMERGENCY": "CRITICAL",
    "NOTICE": "INFO",
    "DEBUG": "INFO",
    "TRACE": "INFO",
}
ALLOWED_SUFFIXES = (".log", ".txt", ".csv")

LEVEL_COLUMNS = {"level", "severity", "loglevel", "log_level"}
MESSAGE_COLUMNS = {"message", "content", "log", "text", "line"}
HEADER_NAMES = {
    "message",
    "content",
    "log",
    "text",
    "line",
    "timestamp",
    "time",
    "ts",
    "level",
    "severity",
    "loglevel",
    "log_level",
    "service",
}


def infer_level(text: str, default: str = "ERROR") -> str:
    """Return the first explicit level token, else ``default``.

    Handles syslog and Apache flavours: ``NOTICE``/``DEBUG`` are INFO,
    ``ERR``/``SEVERE`` are ERROR and ``FATAL``/``ALERT``/``EMERG`` are CRITICAL.
    Uploads keep the historical ``ERROR`` default; the Web Import route passes
    ``INFO`` because a fetched page is not an error report.
    """
    match = LEVEL_PATTERN.search(text)
    if not match:
        return default
    level = match.group(1).upper()
    return LEVEL_ALIASES.get(level, level)


def parse_lines(filename: str, content: str) -> list[str]:
    if not filename.lower().endswith(".csv"):
        return [line.strip() for line in content.splitlines() if line.strip()]
    reader = csv.reader(io.StringIO(content))
    lines: list[str] = []
    level_idx: int | None = None
    message_idx: int | None = None
    header_seen = False
    for row_index, row in enumerate(reader):
        cells = [cell.strip() for cell in row]
        if not any(cells):
            continue
        # Detect a header row and remember which columns hold the level and the
        # message. Without a recognised header we keep the historical behaviour
        # (longest cell wins, level defaults to ERROR).
        if row_index == 0 and any(
            cell.lower() in HEADER_NAMES for cell in cells if cell
        ):
            header_seen = True
            for i, cell in enumerate(cells):
                name = cell.lower()
                if name in LEVEL_COLUMNS and level_idx is None:
                    level_idx = i
                if name in MESSAGE_COLUMNS and message_idx is None:
                    message_idx = i
            continue
        if message_idx is not None and message_idx < len(cells) and cells[message_idx]:
            message = cells[message_idx]
        else:
            candidates = [(i, c) for i, c in enumerate(cells) if c and i != level_idx]
            if not candidates:
                candidates = [(i, c) for i, c in enumerate(cells) if c]
            message = max(candidates, key=lambda pair: len(pair[1]))[1] if candidates else ""
        if not message:
            continue
        level_val = ""
        if level_idx is not None and level_idx < len(cells):
            level_val = cells[level_idx]
        if level_val:
            # Prepend so infer_level() picks the CSV's level; the leading level
            # tag is stripped during normalization, so classification text is
            # unaffected.
            lines.append(f"{level_val} {message}")
        else:
            lines.append(message)
    return lines


def _upload_payload(upload: Upload) -> dict:
    return {
        "id": upload.id,
        "batch_id": upload.id,
        "filename": upload.filename,
        "size_bytes": upload.size_bytes,
        "rows_total": upload.rows_total,
        "rows_ok": upload.rows_ok,
        "rows_failed": upload.rows_failed,
        "status": upload.status,
        "summary": json.loads(upload.summary) if upload.summary else None,
        "error": upload.error,
        "created_at": upload.created_at.isoformat(),
        "finished_at": upload.finished_at.isoformat() if upload.finished_at else None,
    }


def _process(app, upload_id: int, lines: list[str]) -> None:
    session = app.state.sessionmaker()
    try:
        upload = session.get(Upload, upload_id)
        if upload is None:
            return
        meta = json.loads(upload.summary or "{}") if upload.summary else {}
        upload.status = "running"
        session.commit()
        started = time.perf_counter()
        systems = system_lookup(session)
        total = len(lines)
        timings: dict[str, float] = {}
        emit(
            "upload.progress",
            {"upload_id": upload.id, "processed": 0, "total": total, "percent": 0.0},
            room="authenticated",
        )

        levels = [infer_level(line) for line in lines]
        timestamps = [parse_log_timestamp(line) for line in lines]
        stage = time.perf_counter()
        classified, _templates = classify_lines_batch(app.state.pipeline, lines, levels)
        timings["classify_ms"] = (time.perf_counter() - stage) * 1000

        rows = [
            (line, level, timestamp, result)
            for line, level, timestamp, result in zip(lines, levels, timestamps, classified)
            if result is not None
        ]
        failed = total - len(rows)

        stage = time.perf_counter()
        pairs = store_results_bulk(
            session,
            [result for _line, _level, _ts, result in rows],
            raw_texts=[line for line, _level, _ts, _result in rows],
            levels=[level for _line, level, _ts, _result in rows],
            timestamps=[timestamp for _line, _level, timestamp, _result in rows],
            service="upload",
            host=None,
            source="upload",
            upload_id=upload.id,
            systems=systems,
            system_key=upload.filename,
            system_name=upload.filename,
        )
        timings["persist_ms"] = (time.perf_counter() - stage) * 1000
        emit(
            "upload.progress",
            {
                "upload_id": upload.id,
                "processed": total,
                "total": total,
                "percent": 100.0,
            },
            room="authenticated",
        )

        stage = time.perf_counter()
        evaluate_rules_batch(session, pairs)
        timings["rules_ms"] = (time.perf_counter() - stage) * 1000

        ok = len(pairs)
        categories: Counter[str] = Counter(result.category for _l, _lv, _t, result in rows)
        severities: Counter[str] = Counter(result.severity for _l, _lv, _t, result in rows)
        confidences = [float(result.confidence) for _l, _lv, _t, result in rows]
        upload.rows_total = total
        upload.rows_ok = ok
        upload.rows_failed = failed
        upload.summary = json.dumps(
            {
                **meta,
                "categories": dict(categories),
                "severities": dict(severities),
                "avg_confidence": round(sum(confidences) / len(confidences), 2) if confidences else 0.0,
                "duration_seconds": round((utcnow() - upload.created_at).total_seconds(), 2),
            }
        )
        upload.status = "done" if failed == 0 else "failed"
        upload.finished_at = utcnow()
        session.commit()

        stage = time.perf_counter()
        correlate_recent(
            session,
            app.state.pipeline,
            since_minutes=15,
            min_logs=4,
            batch_id=upload.id,
            origin="upload",
        )
        session.commit()
        timings["correlate_ms"] = (time.perf_counter() - stage) * 1000
        timings["total_ms"] = (time.perf_counter() - started) * 1000
        log.info(
            "upload.processed id=%d lines=%d ok=%d failed=%d classify_ms=%.0f "
            "persist_ms=%.0f rules_ms=%.0f correlate_ms=%.0f total_ms=%.0f",
            upload.id,
            total,
            ok,
            failed,
            timings["classify_ms"],
            timings["persist_ms"],
            timings["rules_ms"],
            timings.get("correlate_ms", 0.0),
            timings["total_ms"],
        )
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        upload = session.get(Upload, upload_id)
        if upload is not None:
            upload.status = "failed"
            upload.error = str(exc)
            upload.finished_at = utcnow()
            session.commit()
    finally:
        session.close()


def upload_content_hash(filename: str, raw: bytes) -> str:
    """Stable identity for double-ingest protection: filename + exact bytes."""
    digest = hashlib.sha256()
    digest.update(filename.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(raw)
    return digest.hexdigest()


def recent_duplicate(db: Session, content_hash: str) -> Upload | None:
    """The same upload finishing (or starting) within the duplicate window."""
    since = utcnow() - timedelta(minutes=DUPLICATE_WINDOW_MINUTES)
    rows = db.execute(
        select(Upload).where(Upload.created_at >= since).order_by(Upload.id.desc())
    ).scalars()
    for row in rows:
        try:
            meta = json.loads(row.summary or "{}")
        except (json.JSONDecodeError, TypeError):
            continue
        if meta.get("content_hash") == content_hash and meta.get("source", "upload") == "upload":
            return row
    return None


@router.post("", status_code=201)
async def create_upload(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    filename = file.filename or "upload.log"
    if not filename.lower().endswith(ALLOWED_SUFFIXES):
        raise HTTPException(status_code=400, detail="only .log, .txt and .csv files are supported")
    raw = await file.read()
    settings = request.app.state.settings
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="file is larger than the configured limit")
    content = raw.decode("utf-8", errors="replace")
    lines = parse_lines(filename, content)[: settings.max_upload_rows]
    if not lines:
        raise HTTPException(status_code=400, detail="file contains no log lines")

    content_hash = upload_content_hash(filename, raw)
    duplicate = recent_duplicate(db, content_hash)
    if duplicate is not None:
        return _upload_payload(duplicate)

    upload = Upload(
        user_id=user.id,
        filename=filename[:255],
        size_bytes=len(raw),
        rows_total=len(lines),
        status="queued",
        summary=json.dumps({"content_hash": content_hash, "source": "upload"}),
    )
    db.add(upload)
    db.flush()
    record_audit(
        db,
        user_id=user.id,
        action="upload.create",
        entity_type="upload",
        entity_id=upload.id,
        meta={"filename": filename, "rows": len(lines)},
        ip=client_ip(request),
    )
    db.commit()
    upload_id = upload.id

    await run_in_threadpool(_process, request.app, upload_id, lines)
    db.expire_all()
    refreshed = db.get(Upload, upload_id)
    return _upload_payload(refreshed)


@router.get("")
def list_uploads(
    page: int = 1,
    size: int = 20,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    total = int(db.execute(select(func.count(Upload.id))).scalar_one())
    rows = db.execute(
        select(Upload).order_by(Upload.id.desc()).offset((page - 1) * size).limit(size)
    ).scalars()
    return {"items": [_upload_payload(row) for row in rows], "total": total, "page": page, "size": size}


@router.get("/{upload_id}")
def get_upload(
    upload_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    upload = db.get(Upload, upload_id)
    if upload is None:
        raise HTTPException(status_code=404, detail="upload not found")
    return _upload_payload(upload)


@router.get("/{upload_id}/results")
def upload_results(
    upload_id: int,
    page: int = 1,
    size: int = 50,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    upload = db.get(Upload, upload_id)
    if upload is None:
        raise HTTPException(status_code=404, detail="upload not found")
    total = int(
        db.execute(select(func.count(Log.id)).where(Log.ingest_batch_id == upload_id)).scalar_one()
    )
    rows = db.execute(
        select(Log, Prediction)
        .join(Prediction, Prediction.log_id == Log.id)
        .where(Log.ingest_batch_id == upload_id)
        .order_by(Log.id)
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return {
        "upload": _upload_payload(upload),
        "items": [
            {
                "log_id": log.id,
                "raw_text": log.raw_text,
                "level": log.level,
                "category": prediction.category,
                "severity": prediction.severity,
                "confidence": round(prediction.confidence, 2),
                "band": prediction.band,
                "abstained": prediction.abstained,
            }
            for log, prediction in rows
        ],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/{upload_id}/export.csv")
def export_csv(
    upload_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> StreamingResponse:
    upload = db.get(Upload, upload_id)
    if upload is None:
        raise HTTPException(status_code=404, detail="upload not found")
    rows = db.execute(
        select(Log, Prediction)
        .join(Prediction, Prediction.log_id == Log.id)
        .where(Log.ingest_batch_id == upload_id)
        .order_by(Log.id)
    ).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["log_id", "ts", "level", "category", "severity", "confidence", "band", "raw_text"])
    for log, prediction in rows:
        writer.writerow(
            [
                log.id,
                log.ts.isoformat(),
                log.level,
                prediction.category,
                prediction.severity,
                round(prediction.confidence, 2),
                prediction.band,
                log.raw_text,
            ]
        )
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="upload-{upload_id}.csv"'},
    )
