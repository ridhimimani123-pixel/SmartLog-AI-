"""Persist pipeline results. The UI never recomputes a classification."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import datetime
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.avatar import avatar_color
from app.core.config import get_settings
from app.db.models import Log, ModelRun, Prediction, System, utcnow
from app.ml.pipeline import StageTrace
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
        cluster_label=_batch_cluster_label(result),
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


def _batch_cluster_label(result: Any) -> int | None:
    """The DBSCAN label this line's ingest batch assigned, if any."""
    if getattr(result, "stage_used", None) != "dbscan":
        return None
    label = (getattr(result, "cluster", None) or {}).get("cluster_id")
    return int(label) if label is not None else None


def cluster_abstained_vectors(
    vectors: list[np.ndarray] | np.ndarray, *, eps: float, min_samples: int
) -> list[int]:
    """Cosine DBSCAN over abstained embeddings; one label per vector (-1 = noise).

    Shared by the ingest batch stage and ``tools/backfill_dbscan.py`` so both use
    exactly the same metric, eps and min_samples. Nothing is padded or seeded:
    below ``min_samples`` every point is noise by definition and comes back -1.
    """
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or len(matrix) < max(2, min_samples):
        return [-1] * len(matrix)

    from sklearn.cluster import DBSCAN

    labels = DBSCAN(eps=eps, min_samples=min_samples, metric="cosine").fit_predict(matrix)
    return [int(label) for label in labels.tolist()]


def _cluster_abstained_templates(
    results: dict[tuple[str, str], Any | None],
    line_keys: list[tuple[str, str]],
    vectors: dict[tuple[str, str], Any],
    *,
    eps: float,
    min_samples: int,
) -> int:
    """Run one DBSCAN over the batch's abstained lines and relabel its clusters.

    Only lines the pipeline left at ``stage_used == "abstain"`` are candidates:
    rule, model, level and LLM decisions are never revisited. Points in a dense
    cluster (label != -1) keep the Unknown Anomaly category and move to
    ``stage_used = "dbscan"``; noise points stay abstained, so nothing is
    invented. Returns the number of distinct templates that were assigned.

    Duplicate lines each contribute their template's vector, so a burst of the
    same unknown line counts towards a cluster exactly as it appears in the file.
    """
    if min_samples < 2:
        return 0
    keys: list[tuple[str, str]] = []
    rows: list[np.ndarray] = []
    for key in line_keys:
        result = results.get(key)
        if result is None or getattr(result, "stage_used", None) != "abstain":
            continue
        vector = vectors.get(key)
        if vector is None:
            continue
        keys.append(key)
        rows.append(np.asarray(vector, dtype=np.float32).reshape(-1))
    if len(rows) < min_samples:
        # DBSCAN can only return noise below min_samples, so skip the fit.
        return 0

    started = time.perf_counter()
    label_list = cluster_abstained_vectors(rows, eps=eps, min_samples=min_samples)
    fit_ms = (time.perf_counter() - started) * 1000
    sizes: dict[int, int] = {}
    for label in label_list:
        if label != -1:
            sizes[label] = sizes.get(label, 0) + 1

    assigned: set[tuple[str, str]] = set()
    for key, label in zip(keys, label_list):
        if label == -1 or key in assigned:
            continue
        result = results.get(key)
        if result is None or getattr(result, "stage_used", None) != "abstain":
            continue
        assigned.add(key)
        results[key] = replace(
            result,
            stage_used="dbscan",
            cluster={
                "cluster_id": label,
                "is_noise": False,
                "distance": None,
                "source": "batch_dbscan",
            },
            trail=result.trail
            + (
                StageTrace(
                    "stage3",
                    "DBSCAN (batch)",
                    "assigned",
                    f"cluster {label} from {sizes.get(label, 0)} abstained lines in "
                    f"this batch (cosine, eps={eps:g}, min_samples={min_samples}); "
                    f"fit {fit_ms:.1f} ms for {len(rows)} points",
                    0.0,
                ),
            ),
        )
    return len(assigned)


def classify_lines_batch(
    pipeline,
    lines: list[str],
    levels: list[str | None],
    *,
    dbscan_eps: float | None = None,
    dbscan_min_samples: int | None = None,
) -> tuple[list[Any | None], int]:
    """Classify each distinct (normalized template, level) once and map back.

    A file of near-identical log lines becomes a handful of unique templates:
    the embeddings are encoded in one batched call, only those templates run
    through the pipeline, and the per-line results are the same because the
    pipeline is deterministic for identical normalized text.

    After the per-line decisions, one DBSCAN pass over the batch's abstained
    lines clusters what the pipeline could not answer (stage 3).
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
    template_vectors: dict[tuple[str, str], Any] = {}
    for position, ((key, level), index) in enumerate(templates):
        kwargs: dict[str, Any] = {"level": level, "explain": False}
        if vectors is not None:
            kwargs["vector"] = vectors[position]
            template_vectors[(key, level)] = vectors[position]
        try:
            results[(key, level)] = pipeline.classify(lines[index], **kwargs)
        except Exception:  # noqa: BLE001 - one bad template must not lose the batch
            results[(key, level)] = None

    if template_vectors and results:
        settings = get_settings()
        _cluster_abstained_templates(
            results,
            [(key, level) for key, level in zip(keys, levels)],
            template_vectors,
            eps=float(settings.dbscan_eps if dbscan_eps is None else dbscan_eps),
            min_samples=int(
                settings.dbscan_min_samples
                if dbscan_min_samples is None
                else dbscan_min_samples
            ),
        )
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
