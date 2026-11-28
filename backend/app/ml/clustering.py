"""Stage 3: DBSCAN clustering of embeddings for the anomaly explorer.

DBSCAN has no ``predict`` for new points, so :class:`ClusterAssigner` stores the
core samples and assigns a query to the nearest core cluster when it is within
``eps``; anything further away stays noise. This is exactly what the explorer
shows when the user changes ``eps`` and re-clusters.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

__all__ = [
    "ClusterResult",
    "run_dbscan",
    "select_eps",
    "reduce_2d",
    "cluster_profile",
    "ClusterAssigner",
]


@dataclass(frozen=True)
class ClusterResult:
    labels: np.ndarray
    n_clusters: int
    n_noise: int
    eps: float
    min_samples: int

    @property
    def noise_ratio(self) -> float:
        return float(self.n_noise / max(1, len(self.labels)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "n_clusters": self.n_clusters,
            "n_noise": self.n_noise,
            "noise_ratio": round(self.noise_ratio, 4),
            "eps": self.eps,
            "min_samples": self.min_samples,
            "n_points": int(len(self.labels)),
        }


def run_dbscan(
    embeddings: np.ndarray, eps: float = 0.35, min_samples: int = 5
) -> tuple[ClusterResult, np.ndarray]:
    from sklearn.cluster import DBSCAN

    matrix = np.asarray(embeddings, dtype=np.float32)
    labels = DBSCAN(eps=eps, min_samples=min_samples, metric="cosine").fit_predict(matrix)
    clusters = set(labels.tolist()) - {-1}
    return (
        ClusterResult(
            labels=labels,
            n_clusters=len(clusters),
            n_noise=int(np.sum(labels == -1)),
            eps=eps,
            min_samples=min_samples,
        ),
        labels,
    )


def _template_centroids(
    embeddings: np.ndarray, template_ids: Sequence[str]
) -> tuple[np.ndarray, int]:
    """One L2-normalized centroid per template, in sorted template order."""
    groups: dict[str, list[int]] = {}
    for index, template in enumerate(template_ids):
        groups.setdefault(str(template), []).append(index)
    centroids: list[np.ndarray] = []
    for template in sorted(groups):
        block = embeddings[groups[template]]
        centroid = block.mean(axis=0)
        norm = float(np.linalg.norm(centroid))
        centroids.append(centroid / norm if norm > 0 else centroid)
    return np.asarray(centroids, dtype=np.float32), len(groups)


def select_eps(
    embeddings: np.ndarray,
    template_ids: Sequence[str] | None = None,
    min_samples: int = 5,
    *,
    max_points: int = 2000,
    seed: int = 42,
) -> dict[str, float | int | str | None]:
    """Pick ``eps`` from the k-distance elbow of the *training* embeddings.

    Passing ``template_ids`` first collapses every template to one centroid, so
    the elbow reflects the semantic distance between *situations* rather than the
    near-duplicate distance between rows of the same template (each template has
    ~100 copies in the pool, which previously pinned eps at ~0.02).

    Only training data is used, so the choice is independent of the test split
    and the unseen families.
    """
    from sklearn.neighbors import NearestNeighbors

    matrix = np.asarray(embeddings, dtype=np.float32)
    if matrix.ndim != 2 or len(matrix) < 2:
        raise ValueError("need a 2-D array with at least two rows")

    template_count: int | None = None
    if template_ids is not None:
        if len(template_ids) != len(matrix):
            raise ValueError("template_ids must align with the embeddings")
        matrix, template_count = _template_centroids(matrix, template_ids)
        if len(matrix) < 2:
            raise ValueError("need at least two templates to choose eps")

    neighbours = max(2, min(int(min_samples), len(matrix)))
    query = matrix
    if len(matrix) > max_points:
        rng = np.random.default_rng(seed)
        query = matrix[np.sort(rng.choice(len(matrix), size=max_points, replace=False))]

    index = NearestNeighbors(n_neighbors=neighbours, metric="cosine").fit(matrix)
    distances, _ = index.kneighbors(query)
    k_distances = np.sort(distances[:, -1])

    if k_distances[0] == k_distances[-1]:
        eps = float(k_distances[-1])
        knee_index = 0
    else:
        x = np.linspace(0.0, 1.0, len(k_distances))
        y = (k_distances - k_distances[0]) / (k_distances[-1] - k_distances[0])
        knee_index = int(np.argmax(y - x))
        eps = float(k_distances[knee_index])

    method = (
        "k-distance elbow on per-template centroid embeddings "
        "(deduplicated by template_id, training pool only)"
        if template_count is not None
        else "k-distance elbow on training pool embeddings"
    )
    return {
        "eps": round(eps, 6),
        "min_samples": int(min_samples),
        "k_used": int(neighbours),
        "method": method,
        "space": "template_centroids" if template_count is not None else "rows",
        "n_templates": template_count,
        "knee_quantile": round(knee_index / max(1, len(k_distances) - 1), 4),
        "k_distance_p50": round(float(np.percentile(k_distances, 50)), 6),
        "k_distance_p90": round(float(np.percentile(k_distances, 90)), 6),
        "sampled_points": int(len(k_distances)),
    }


def reduce_2d(embeddings: np.ndarray, method: str = "pca", seed: int = 42) -> np.ndarray:
    matrix = np.asarray(embeddings, dtype=np.float32)
    if method == "umap":
        try:
            import umap  # type: ignore

            return np.asarray(
                umap.UMAP(n_components=2, random_state=seed, metric="cosine").fit_transform(matrix),
                dtype=np.float32,
            )
        except Exception:  # noqa: BLE001 - UMAP is optional
            method = "pca"
    if method != "pca":
        raise ValueError(f"unsupported reducer: {method}")
    from sklearn.decomposition import PCA

    return np.asarray(PCA(n_components=2, random_state=seed).fit_transform(matrix), dtype=np.float32)


def cluster_profile(
    labels: Sequence[int], categories: Sequence[str]
) -> dict[int, dict[str, Any]]:
    """Dominant category and purity per cluster (noise cluster -1 excluded)."""
    grouped: dict[int, list[str]] = {}
    for label, category in zip(labels, categories):
        if int(label) == -1:
            continue
        grouped.setdefault(int(label), []).append(str(category))

    profile: dict[int, dict[str, Any]] = {}
    for label, members in sorted(grouped.items()):
        counts: dict[str, int] = {}
        for category in members:
            counts[category] = counts.get(category, 0) + 1
        dominant = max(counts, key=counts.get)
        profile[label] = {
            "size": len(members),
            "dominant_category": dominant,
            "purity": round(counts[dominant] / len(members), 4),
            "counts": dict(sorted(counts.items())),
        }
    return profile


class ClusterAssigner:
    """Assign new embeddings to DBSCAN clusters via nearest core sample."""

    def __init__(self, eps: float = 0.35, min_samples: int = 5) -> None:
        self.eps = eps
        self.min_samples = min_samples
        self._components: np.ndarray | None = None
        self._component_labels: np.ndarray | None = None
        self.result: ClusterResult | None = None

    @property
    def fitted(self) -> bool:
        return self._components is not None

    def fit(self, embeddings: np.ndarray) -> "ClusterAssigner":
        from sklearn.cluster import DBSCAN

        matrix = np.asarray(embeddings, dtype=np.float32)
        model = DBSCAN(eps=self.eps, min_samples=self.min_samples, metric="cosine").fit(matrix)
        labels = model.labels_
        self._components = np.asarray(model.components_, dtype=np.float32)
        self._component_labels = labels[model.core_sample_indices_]
        self.result = ClusterResult(
            labels=labels,
            n_clusters=len(set(labels.tolist()) - {-1}),
            n_noise=int(np.sum(labels == -1)),
            eps=self.eps,
            min_samples=self.min_samples,
        )
        return self

    def assign(self, vectors: np.ndarray) -> list[dict[str, Any]]:
        from sklearn.neighbors import NearestNeighbors

        if self._components is None or self._component_labels is None:
            return [{"cluster_id": None, "is_noise": True, "distance": None}] * len(vectors)
        matrix = np.atleast_2d(np.asarray(vectors, dtype=np.float32))
        index = NearestNeighbors(n_neighbors=1, metric="cosine").fit(self._components)
        distances, indices = index.kneighbors(matrix)
        assigned: list[dict[str, Any]] = []
        for distance, idx in zip(distances[:, 0], indices[:, 0]):
            inside = float(distance) <= self.eps
            assigned.append(
                {
                    "cluster_id": int(self._component_labels[int(idx)]) if inside else -1,
                    "is_noise": not inside,
                    "distance": round(float(distance), 6),
                }
            )
        return assigned
