"""Stage-3 explorer: cluster only what the pipeline could not confidently answer."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import category_label
from app.db.models import (
    Cluster,
    ClusterMember,
    ClusterRun,
    Feedback,
    Log,
    Prediction,
    utcnow,
)
from app.ml.clustering import reduce_2d, run_dbscan

LOW_CONFIDENCE = 60.0
MAX_POINTS = 4000
NOISE_TOKENS = {"__num__", "__ts__", "__time__", "__ip__", "__id__", "__hex__", "__uuid__", "__url__", "__email__"}


def _candidates(db: Session) -> list[tuple[Log, Prediction]]:
    return db.execute(
        select(Log, Prediction)
        .join(Prediction, Prediction.log_id == Log.id)
        .where((Prediction.abstained.is_(True)) | (Prediction.confidence < LOW_CONFIDENCE))
        .order_by(Log.ts.desc())
        .limit(MAX_POINTS)
    ).all()


def _top_terms(texts: list[str], limit: int = 6) -> list[str]:
    counts: Counter[str] = Counter()
    for text in texts:
        for token in text.split():
            if token in NOISE_TOKENS or len(token) < 3:
                continue
            counts[token] += 1
    return [token for token, _ in counts.most_common(limit)]


def recluster(db: Session, pipeline, *, eps: float, min_samples: int) -> ClusterRun:
    rows = _candidates(db)
    if len(rows) < max(10, min_samples * 2):
        raise ValueError("not enough abstained/low-confidence logs to cluster yet")

    logs = [row[0] for row in rows]
    vectors = np.asarray(
        pipeline.embedder.encode([log.normalized_text for log in logs]), dtype=np.float32
    )
    result, labels = run_dbscan(vectors, eps=eps, min_samples=min_samples)
    points = reduce_2d(vectors, method="pca")

    silhouette = None
    if 2 <= result.n_clusters and len(vectors) <= 3000:
        from sklearn.metrics import silhouette_score

        mask = labels != -1
        if len(set(labels[mask].tolist())) >= 2:
            silhouette = float(silhouette_score(vectors[mask], labels[mask], metric="cosine"))

    run = ClusterRun(
        eps=eps,
        min_samples=min_samples,
        n_clusters=result.n_clusters,
        noise_ratio=result.noise_ratio,
        silhouette=silhouette,
    )
    db.add(run)
    db.flush()

    for label in sorted(set(labels.tolist())):
        member_indices = [i for i, value in enumerate(labels.tolist()) if value == label]
        cluster_points = points[member_indices]
        centroid_vector = vectors[member_indices].mean(axis=0)
        centroid_vector = centroid_vector / max(float(np.linalg.norm(centroid_vector)), 1e-9)
        distances = 1.0 - vectors[member_indices] @ centroid_vector
        cluster = Cluster(
            run_id=run.id,
            label=int(label),
            name=None,
            summary=None,
            size=len(member_indices),
            is_noise=int(label) == -1,
            centroid=json.dumps(
                [round(float(cluster_points[:, 0].mean()), 4), round(float(cluster_points[:, 1].mean()), 4)]
            ),
            top_terms=json.dumps(
                _top_terms([logs[i].normalized_text for i in member_indices])
            ),
            mapped_category=None,
        )
        db.add(cluster)
        db.flush()
        for position, index in enumerate(member_indices):
            db.add(
                ClusterMember(
                    cluster_id=cluster.id,
                    log_id=logs[index].id,
                    distance=round(float(distances[position]), 6),
                )
            )
    db.commit()
    return run


def latest_run(db: Session) -> ClusterRun | None:
    return db.execute(select(ClusterRun).order_by(ClusterRun.id.desc())).scalars().first()


def cluster_payload(db: Session, run: ClusterRun) -> list[dict[str, Any]]:
    clusters = db.execute(
        select(Cluster).where(Cluster.run_id == run.id).order_by(Cluster.is_noise, Cluster.size.desc())
    ).scalars().all()
    return [
        {
            "id": cluster.id,
            "label": cluster.label,
            "name": cluster.name,
            "summary": cluster.summary,
            "size": cluster.size,
            "is_noise": cluster.is_noise,
            "centroid": json.loads(cluster.centroid or "[]"),
            "top_terms": json.loads(cluster.top_terms or "[]"),
            "user_labeled": cluster.user_labeled,
            "mapped_category": cluster.mapped_category,
        }
        for cluster in clusters
    ]


def scatter(db: Session, pipeline, run: ClusterRun) -> dict[str, Any]:
    members = db.execute(
        select(ClusterMember, Cluster, Log, Prediction)
        .join(Cluster, ClusterMember.cluster_id == Cluster.id)
        .join(Log, ClusterMember.log_id == Log.id)
        .join(Prediction, Prediction.log_id == Log.id)
        .where(Cluster.run_id == run.id)
    ).all()
    if not members:
        return {"run_id": run.id, "points": []}
    texts = [log.normalized_text for _, _, log, _ in members]
    vectors = np.asarray(pipeline.embedder.encode(texts), dtype=np.float32)
    points_2d = reduce_2d(vectors, method="pca")
    points = []
    for index, (member, cluster, log, prediction) in enumerate(members):
        points.append(
            {
                "log_id": log.id,
                "x": round(float(points_2d[index, 0]), 5),
                "y": round(float(points_2d[index, 1]), 5),
                "cluster_id": cluster.id,
                "cluster_label": cluster.label,
                "cluster_name": cluster.name,
                "is_noise": cluster.is_noise,
                "category": prediction.category,
                "confidence": round(prediction.confidence, 2),
                "text": log.raw_text[:220],
            }
        )
    return {"run_id": run.id, "eps": run.eps, "min_samples": run.min_samples, "points": points}


def label_cluster(
    db: Session, cluster: Cluster, *, category: str, name: str | None, user_id: int | None
) -> int:
    cluster.mapped_category = category
    cluster.user_labeled = True
    if name:
        cluster.name = name
    elif not cluster.name:
        cluster.name = category_label(category)

    member_logs = db.execute(
        select(Log, Prediction)
        .join(ClusterMember, ClusterMember.log_id == Log.id)
        .join(Prediction, Prediction.log_id == Log.id)
        .where(ClusterMember.cluster_id == cluster.id)
    ).all()
    created = 0
    for log, prediction in member_logs:
        db.add(
            Feedback(
                log_id=log.id,
                incident_id=None,
                user_id=user_id,
                action="correct",
                predicted_category=prediction.category,
                corrected_category=category,
                predicted_severity=prediction.severity,
                corrected_severity=None,
                note=f"Cluster {cluster.id} labelled {category}",
            )
        )
        created += 1
    db.flush()
    return created
