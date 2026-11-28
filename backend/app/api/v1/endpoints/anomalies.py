from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, get_db, get_pipeline, require_role
from app.db.models import Cluster, User
from app.realtime import emit
from app.schemas import ClusterLabelIn, ReclusterIn
from app.services.anomalies import (
    cluster_payload,
    label_cluster,
    latest_run,
    recluster,
    scatter,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/anomalies", tags=["anomalies"])


def _run_payload(run) -> dict:
    return {
        "id": run.id,
        "eps": run.eps,
        "min_samples": run.min_samples,
        "n_clusters": run.n_clusters,
        "noise_ratio": run.noise_ratio,
        "silhouette": run.silhouette,
        "created_at": run.created_at.isoformat(),
    }


@router.get("/clusters")
def clusters(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict:
    run = latest_run(db)
    if run is None:
        return {"run": None, "clusters": []}
    return {"run": _run_payload(run), "clusters": cluster_payload(db, run)}


@router.get("/scatter")
def scatter_points(
    db: Session = Depends(get_db),
    pipeline=Depends(get_pipeline),
    _: User = Depends(get_current_user),
) -> dict:
    run = latest_run(db)
    if run is None:
        raise HTTPException(status_code=404, detail="no clustering run yet")
    return scatter(db, pipeline, run)


@router.post("/recluster")
def recluster_endpoint(
    payload: ReclusterIn,
    request: Request,
    db: Session = Depends(get_db),
    pipeline=Depends(get_pipeline),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    es = payload.eps
    min_samples = payload.min_samples
    if es is None or min_samples is None:
        calibration_path = request.app.state.settings.artifacts_path / "calibration.json"
        dbscan = {}
        if calibration_path.exists():
            dbscan = json.loads(calibration_path.read_text(encoding="utf-8")).get("dbscan", {})
        es = es or float(dbscan.get("eps", 0.35))
        min_samples = min_samples or int(dbscan.get("min_samples", 5))
    try:
        run = recluster(db, pipeline, eps=es, min_samples=min_samples)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        db,
        user_id=user.id,
        action="anomalies.recluster",
        entity_type="cluster_run",
        entity_id=run.id,
        meta={"eps": es, "min_samples": min_samples, "n_clusters": run.n_clusters},
        ip=client_ip(request),
    )
    db.commit()
    emit(
        "anomalies.reclustered",
        {"run_id": run.id, "n_clusters": run.n_clusters, "noise_ratio": run.noise_ratio},
        room="authenticated",
    )
    return {"run": _run_payload(run), "clusters": cluster_payload(db, run)}


@router.post("/clusters/{cluster_id}/label")
def label(
    cluster_id: int,
    payload: ClusterLabelIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin", "analyst")),
) -> dict:
    cluster = db.get(Cluster, cluster_id)
    if cluster is None:
        raise HTTPException(status_code=404, detail="cluster not found")
    created = label_cluster(
        db, cluster, category=payload.category, name=payload.name, user_id=user.id
    )
    record_audit(
        db,
        user_id=user.id,
        action="cluster.label",
        entity_type="cluster",
        entity_id=cluster.id,
        meta={"category": payload.category, "feedback_rows": created},
        ip=client_ip(request),
    )
    db.commit()
    return {
        "cluster_id": cluster.id,
        "mapped_category": cluster.mapped_category,
        "name": cluster.name,
        "feedback_rows": created,
    }
