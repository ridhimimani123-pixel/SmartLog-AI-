from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_role
from app.db.models import ModelClassMetric, ModelRun, User
from app.services.retrain import start_retrain

router = APIRouter(prefix="/models", tags=["models"])


@router.get("/metrics")
def metrics(
    request: Request,
    _: User = Depends(get_current_user),
) -> dict:
    path = request.app.state.settings.artifacts_path / "metrics.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="metrics.json not found; run the ML evaluation")
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/curve")
def curve(
    request: Request,
    kind: str = "reliability",
    _: User = Depends(get_current_user),
) -> dict:
    path = request.app.state.settings.artifacts_path / "metrics.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="metrics.json not found")
    payload = json.loads(path.read_text(encoding="utf-8"))
    test = payload.get("test", {})
    if kind == "roc" or kind == "pr":
        key = "roc" if kind == "roc" else "pr"
        return {name: data.get(key, []) for name, data in test.get("roc_pr", {}).items()}
    if kind == "reliability":
        return test.get("reliability", {})
    if kind == "confidence":
        return test.get("confidence_histogram", {})
    raise HTTPException(status_code=400, detail="kind must be roc, pr, reliability or confidence")


@router.get("/runs")
def runs(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    rows = db.execute(select(ModelRun).order_by(ModelRun.trained_at.desc())).scalars()
    items = []
    for run in rows:
        per_class = list(
            db.execute(
                select(ModelClassMetric).where(ModelClassMetric.model_run_id == run.id)
            ).scalars()
        )
        items.append(
            {
                "id": run.id,
                "version": run.version,
                "trained_at": run.trained_at.isoformat(),
                "n_train": run.n_train,
                "n_test": run.n_test,
                "n_feedback_rows": run.n_feedback_rows,
                "accuracy": run.accuracy,
                "macro_f1": run.macro_f1,
                "weighted_f1": run.weighted_f1,
                "ece": run.ece,
                "brier": run.brier,
                "top3_accuracy": run.top3_accuracy,
                "calibration_method": run.calibration_method,
                "artifact_dir": run.artifact_dir,
                "is_active": run.is_active,
                "notes": run.notes,
                "per_class": [
                    {
                        "category": metric.category,
                        "precision": metric.precision,
                        "recall": metric.recall,
                        "f1": metric.f1,
                        "support": metric.support,
                    }
                    for metric in per_class
                ],
            }
        )
    return {"items": items, "total": len(items)}


@router.post("/retrain", status_code=202)
def retrain(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
) -> dict:
    try:
        result = start_retrain(request.app, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    from app.services.audit import record_audit

    record_audit(
        db,
        user_id=user.id,
        action="model.retrain",
        entity_type="model_run",
        entity_id=result["version"],
        meta={"feedback_rows": result["feedback_rows"]},
    )
    db.commit()
    return {"status": "started", **result}
