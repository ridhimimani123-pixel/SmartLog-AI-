"""Persist pipeline results. The UI never recomputes a classification."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.avatar import avatar_color
from app.db.models import Log, ModelRun, Prediction, System, utcnow
from app.ml.preprocess import preprocess
from app.realtime import emit


#: ``systems.key`` is String(24); sources are bounded to fit.
SYSTEM_KEY_MAX = 24


def system_lookup(db: Session) -> dict[str, int]:
    return {row.key: row.id for row in db.execute(select(System)).scalars()}


def ensure_system(db: Session, key: str | None, *, name: str | None = None) -> int | None:
    """Return the id for ``key``, creating the system on first sight of a source."""
    key = (key or "").strip()[:SYSTEM_KEY_MAX]
    if not key:
        return None
    row = db.execute(select(System).where(System.key == key)).scalar_one_or_none()
    if row is not None:
        return row.id
    row = System(key=key, name=(name or key).strip()[:60] or key, color=avatar_color(key))
    db.add(row)
    db.flush()
    return row.id


def resolve_system_id(
    db: Session,
    systems: dict[str, int],
    system_key: str | None,
    *,
    name: str | None = None,
) -> int | None:
    """Cached lookup that falls back to creating the system from the source."""
    key = (system_key or "").strip()[:SYSTEM_KEY_MAX]
    if not key:
        return None
    if key not in systems:
        systems[key] = ensure_system(db, key, name=name)  # type: ignore[assignment]
    return systems[key]


def active_model_run_id(db: Session) -> int | None:
    return db.execute(select(ModelRun.id).where(ModelRun.is_active.is_(True))).scalar_one_or_none()


def _token_contributions(result: Any) -> list[dict[str, Any]]:
    explanation = result.explanation or {}
    items: list[dict[str, Any]] = []
    for entry in explanation.get("supporting", []):
        items.append({**entry, "direction": "for"})
    for entry in explanation.get("opposing", []):
        items.append({**entry, "direction": "against"})
    return items


def _build_log(
    result: Any,
    *,
    raw_text: str,
    ts: datetime | None = None,
    system_id: int | None = None,
    service: str | None,
    host: str | None,
    level: str | None,
    source: str,
    upload_id: int | None = None,
) -> Log:
    return Log(
        ts=ts or utcnow(),
        system_id=system_id,
        service=(service or "unknown")[:80],
        host=(host or None) and str(host)[:80],
        # ``None`` is a real value: the line declared no level.
        level=level,
        raw_text=raw_text,
        normalized_text=result.normalized,
        masked=json.dumps(getattr(result, "masked", {}) or {}),
        source=source,
        ingest_batch_id=upload_id,
    )


def _build_prediction(result: Any, log_id: int, *, model_run_id: int | None) -> Prediction:
    return Prediction(
        log_id=log_id,
        model_run_id=model_run_id,
        category=result.category,
        severity=result.severity,
        confidence=float(result.confidence),
        band=result.band,
        abstained=bool(result.abstained),
        top3=json.dumps([dict(item) for item in result.top3]),
        p1=float(result.probability),
        margin=float(result.margin),
        entropy=float(result.entropy),
        ood_distance=float(result.ood_distance),
        ood_risk=float(result.ood_risk),
        stage_used=result.stage_used,
        rule_id=(result.rule or {}).get("rule_id"),
        stage_trail=json.dumps([item.to_dict() for item in result.trail]),
        token_contributions=json.dumps(_token_contributions(result)),
        similar_logs=json.dumps([dict(item) for item in result.similar]),
        llm=json.dumps(
            {
                "suggested": bool(getattr(result, "llm_suggested", False)),
                "needs_review": bool(getattr(result, "needs_review", False)),
            }
        )
        if getattr(result, "llm_suggested", False)
        else None,
        severity_unconfirmed=bool(result.severity_unconfirmed),
        latency_ms=float(result.latency_ms),
    )


def _emit_classified(log: Log, prediction: Prediction) -> None:
    emit(
        "log.classified",
        {
            "log_id": log.id,
            "prediction_id": prediction.id,
            "category": prediction.category,
            "severity": prediction.severity,
            "confidence": round(prediction.confidence, 2),
            "band": prediction.band,
            "abstained": prediction.abstained,
            "stage_used": prediction.stage_used,
            "service": log.service,
            "ts": log.ts.isoformat(),
        },
        room="authenticated",
    )


def store_result(
    db: Session,
    result: Any,
    *,
    raw_text: str,
    ts: datetime | None = None,
    system_key: str | None = None,
    system_name: str | None = None,
    service: str | None,
    host: str | None,
    level: str | None,
    source: str,
    upload_id: int | None = None,
    model_run_id: int | None = None,
    systems: dict[str, int] | None = None,
) -> tuple[Log, Prediction]:
    systems = systems if systems is not None else system_lookup(db)
    system_id = resolve_system_id(db, systems, system_key, name=system_name)
    log = _build_log(
        result,
        raw_text=raw_text,
        ts=ts,
        system_id=system_id,
        service=service,
        host=host,
        level=level,
        source=source,
        upload_id=upload_id,
    )
    db.add(log)
    db.flush()

    prediction = _build_prediction(
        result,
        log.id,
        model_run_id=model_run_id if model_run_id is not None else active_model_run_id(db),
    )
    db.add(prediction)
    db.flush()

    _emit_classified(log, prediction)
    return log, prediction


def classify_lines_batch(
    pipeline,
    lines: list[str],
    levels: list[str | None],
) -> tuple[list[Any | None], int]:
    """Classify each distinct (normalized template, level) once and map back.

    A file of near-identical log lines becomes a handful of unique templates:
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

    results: dict[tuple[str, str], Any | None] = {}
    for position, ((key, level), index) in enumerate(templates):
        kwargs: dict[str, Any] = {"level": level, "explain": False}
        if vectors is not None:
            kwargs["vector"] = vectors[position]
        try:
            results[(key, level)] = pipeline.classify(lines[index], **kwargs)
        except Exception:  # noqa: BLE001 - one bad template must not lose the batch
            results[(key, level)] = None
    return [results[(key, level)] for key, level in zip(keys, levels)], len(templates)


def store_results_bulk(
    db: Session,
    results: list[Any],
    *,
    raw_texts: list[str],
    levels: list[str | None],
    service: str | None = None,
    services: list[str | None] | None = None,
    host: str | None,
    source: str,
    timestamps: list[datetime | None] | None = None,
    system_key: str | None = None,
    upload_id: int | None = None,
    systems: dict[str, int] | None = None,
    model_run_id: int | None = None,
    system_name: str | None = None,
) -> list[tuple[Log, Prediction]]:
    """Persist a whole batch with two flushes instead of two per row.

    The rows are identical to ``store_result``; only the flush granularity
    changes, which is what makes a 500-line import one transaction.
    """
    if not results:
        return []
    systems = systems if systems is not None else system_lookup(db)
    system_id = resolve_system_id(db, systems, system_key, name=system_name)
    run_id = model_run_id if model_run_id is not None else active_model_run_id(db)
    stamps = timestamps if timestamps is not None else [None] * len(results)
    per_row_service = services if services is not None else [service] * len(results)
    logs = [
        _build_log(
            result,
            raw_text=raw_text,
            ts=ts,
            system_id=system_id,
            service=row_service,
            host=host,
            level=level,
            source=source,
            upload_id=upload_id,
        )
        for result, raw_text, level, ts, row_service in zip(
            results, raw_texts, levels, stamps, per_row_service
        )
    ]
    db.add_all(logs)
    db.flush()

    predictions = [
        _build_prediction(result, log.id, model_run_id=run_id)
        for result, log in zip(results, logs)
    ]
    db.add_all(predictions)
    db.flush()

    for log, prediction in zip(logs, predictions):
        _emit_classified(log, prediction)
    return list(zip(logs, predictions))


def classify_and_store(
    db: Session,
    pipeline,
    *,
    text: str,
    level: str | None = None,
    system_key: str | None = None,
    system_name: str | None = None,
    service: str | None = None,
    host: str | None = None,
    source: str = "manual",
    upload_id: int | None = None,
    explain: bool | None = None,
    systems: dict[str, int] | None = None,
    model_run_id: int | None = None,
) -> tuple[Any, Log, Prediction]:
    result = pipeline.classify(text, level=level, explain=explain)
    log, prediction = store_result(
        db,
        result,
        raw_text=text,
        system_key=system_key,
        system_name=system_name,
        service=service,
        host=host,
        level=level,
        source=source,
        upload_id=upload_id,
        systems=systems,
        model_run_id=model_run_id,
    )
    return result, log, prediction
