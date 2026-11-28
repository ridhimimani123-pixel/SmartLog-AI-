"""Retrain Stage 2 with human corrections, without touching the active artifacts.

The new model is written to ``artifacts/runs/<version>`` and recorded as an
inactive ``model_runs`` row. The serving pipeline keeps using the accepted
Phase-2 artifacts, so retraining never silently changes live predictions.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sqlalchemy import func, select

from app.core.constants import TRAINABLE_CATEGORIES
from app.db.models import Feedback, Job, Log, ModelClassMetric, ModelRun, utcnow
from app.ml.calibration import brier_score, expected_calibration_error, top_k_accuracy
from app.ml.classifier import TrainedModel, fit_base_model, fit_calibrated, save_model
from app.ml.preprocess import preprocess
from app.realtime import emit
from ml.config import CALIBRATION_CV, SEED
from ml.train import load_jsonl

MIN_FEEDBACK = 10


def _corrections(db) -> list[tuple[str, str]]:
    rows = db.execute(
        select(Log.raw_text, Feedback.corrected_category)
        .join(Log, Feedback.log_id == Log.id)
        .where(
            Feedback.action == "correct",
            Feedback.corrected_category.is_not(None),
        )
    ).all()
    return [(text, category) for text, category in rows if category in TRAINABLE_CATEGORIES]


def start_retrain(app, user_id: int | None) -> dict:
    session = app.state.sessionmaker()
    try:
        corrections = _corrections(session)
        if len(corrections) < MIN_FEEDBACK:
            raise ValueError(
                f"need at least {MIN_FEEDBACK} corrected logs before retraining; have {len(corrections)}"
            )
        count = session.execute(select(func.count(ModelRun.id))).scalar_one()
        version = f"v{count + 1}-feedback-{len(corrections)}"
        job = Job(
            kind="retrain",
            status="running",
            progress=0.0,
            payload=json.dumps({"version": version, "feedback_rows": len(corrections)}),
        )
        session.add(job)
        session.commit()
        job_id = job.id
    finally:
        session.close()

    thread = threading.Thread(
        target=_run_retrain,
        args=(app, version, job_id, user_id, len(corrections)),
        daemon=True,
        name=f"retrain-{version}",
    )
    thread.start()
    return {"version": version, "job_id": job_id, "feedback_rows": len(corrections)}


def _run_retrain(app, version: str, job_id: int, user_id: int | None, feedback_rows: int) -> None:
    session = app.state.sessionmaker()
    job = session.get(Job, job_id)
    try:
        corrections = _corrections(session)
        pool = load_jsonl(Path("data/synthetic/logs_train_pool.jsonl"))
        test = load_jsonl(Path("data/synthetic/logs_test.jsonl"))

        texts = [preprocess(record["raw_text"]).normalized for record in pool]
        labels = [record["category"] for record in pool]
        texts += [preprocess(text).normalized for text, _ in corrections]
        labels += [category for _, category in corrections]

        embedder = app.state.pipeline.embedder
        vectors = embedder.encode(texts)
        test_vectors = embedder.encode(
            [preprocess(record["raw_text"]).normalized for record in test]
        )
        job.progress = 0.4
        session.commit()

        base = fit_base_model(vectors, labels, seed=SEED)
        calibration_path = app.state.settings.artifacts_path / "calibration.json"
        method = "isotonic"
        if calibration_path.exists():
            method = json.loads(calibration_path.read_text(encoding="utf-8")).get("method", "isotonic")
        calibrated = fit_calibrated(base, vectors, labels, method=method, cv=CALIBRATION_CV, seed=SEED)
        model = TrainedModel(
            base=base,
            calibrated=calibrated,
            classes=tuple(str(value) for value in calibrated.classes_),
            method=method,
        )

        probs = np.asarray(calibrated.predict_proba(test_vectors), dtype=float)
        classes = list(model.classes)
        y_true = np.asarray([classes.index(record["category"]) for record in test], dtype=int)
        predicted = np.asarray(classes)[probs.argmax(axis=1)]
        truth = np.asarray([record["category"] for record in test])

        from sklearn.metrics import f1_score, precision_recall_fscore_support

        accuracy = float(np.mean(predicted == truth))
        macro_f1 = float(f1_score(truth, predicted, average="macro", zero_division=0))
        weighted_f1 = float(f1_score(truth, predicted, average="weighted", zero_division=0))
        ece, _ = expected_calibration_error(probs, y_true)
        brier = brier_score(probs, y_true)
        top3 = top_k_accuracy(probs, y_true, 3)
        precision, recall, f1, support = precision_recall_fscore_support(
            truth, predicted, labels=classes, zero_division=0
        )

        artifact_dir = app.state.settings.artifacts_path / "runs" / version
        artifact_dir.mkdir(parents=True, exist_ok=True)
        save_model(model, artifact_dir / "classifier.joblib", artifact_dir / "calibrator.joblib")
        (artifact_dir / "metrics.json").write_text(
            json.dumps(
                {
                    "version": version,
                    "accuracy": round(accuracy, 6),
                    "macro_f1": round(macro_f1, 6),
                    "weighted_f1": round(weighted_f1, 6),
                    "ece": round(ece, 6),
                    "brier": round(brier, 6),
                    "top3_accuracy": round(top3, 6),
                    "n_train": len(texts),
                    "n_test": len(test),
                    "n_feedback_rows": feedback_rows,
                    "calibration_method": method,
                    "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        run = ModelRun(
            version=version,
            n_train=len(texts),
            n_test=len(test),
            n_feedback_rows=feedback_rows,
            accuracy=accuracy,
            macro_f1=macro_f1,
            weighted_f1=weighted_f1,
            ece=ece,
            brier=brier,
            top3_accuracy=top3,
            calibration_method=method,
            artifact_dir=f"artifacts/runs/{version}",
            is_active=False,
            notes=f"Feedback retrain by user {user_id}; active pipeline unchanged.",
        )
        session.add(run)
        session.flush()
        for index, category in enumerate(classes):
            session.add(
                ModelClassMetric(
                    model_run_id=run.id,
                    category=category,
                    precision=float(precision[index]),
                    recall=float(recall[index]),
                    f1=float(f1[index]),
                    support=int(support[index]),
                )
            )
        session.execute(
            Feedback.__table__.update()
            .where(Feedback.action == "correct", Feedback.corrected_category.is_not(None))
            .values(used_in_model_run_id=run.id)
        )
        job.status = "done"
        job.progress = 1.0
        job.result = json.dumps(
            {
                "model_run_id": run.id,
                "version": version,
                "accuracy": round(accuracy, 6),
                "macro_f1": round(macro_f1, 6),
            }
        )
        job.finished_at = utcnow()
        session.commit()
        emit(
            "model.retrained",
            {
                "version": version,
                "model_run_id": run.id,
                "accuracy": round(accuracy, 6),
                "macro_f1": round(macro_f1, 6),
            },
            room="role:admin",
        )
    except Exception as exc:  # noqa: BLE001 - record the failure for the UI
        session.rollback()
        job = session.get(Job, job_id)
        if job is not None:
            job.status = "failed"
            job.error = str(exc)
            job.finished_at = utcnow()
            session.commit()
    finally:
        session.close()
