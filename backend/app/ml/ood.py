"""Out-of-distribution signal and nearest-neighbour evidence.

``d`` is the mean cosine distance to the K nearest *training* embeddings. Because
raw cosine distances are model-specific, the risk is made scale-free with two
percentiles measured on the training set::

    r = clip((d - D50) / (D90 - D50), 0, 1)

A median training log therefore has ``r = 0`` and anything beyond the 90th
percentile saturates at 1. The same kNN index doubles as the "similar logs"
evidence shown in the Playground.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

__all__ = [
    "OODStats",
    "knn_distances",
    "fit_ood",
    "fit_ood_template_holdout",
    "EvidenceIndex",
]

DEFAULT_K: int = 5


@dataclass(frozen=True)
class OODStats:
    """Percentile calibration of the OOD distance."""

    d50: float
    d90: float
    k: int = DEFAULT_K

    def __post_init__(self) -> None:
        if self.d90 < self.d50:
            raise ValueError("d90 must be >= d50")

    def risk(self, distance: float) -> float:
        """Map a raw kNN distance to ``[0, 1]`` risk."""
        span = max(self.d90 - self.d50, 1e-6)
        return float(np.clip((float(distance) - self.d50) / span, 0.0, 1.0))

    def to_dict(self) -> dict[str, float]:
        return {"d50": round(self.d50, 6), "d90": round(self.d90, 6), "k": self.k}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OODStats":
        return cls(d50=float(data["d50"]), d90=float(data["d90"]), k=int(data.get("k", DEFAULT_K)))


def knn_distances(embeddings: np.ndarray, k: int = DEFAULT_K) -> np.ndarray:
    """Mean cosine distance from each row to its ``k`` nearest *other* rows."""
    from sklearn.neighbors import NearestNeighbors

    matrix = np.asarray(embeddings, dtype=np.float32)
    if matrix.ndim != 2 or len(matrix) < 2:
        raise ValueError("need a 2-D array with at least two rows")
    neighbours = min(k + 1, len(matrix))
    index = NearestNeighbors(n_neighbors=neighbours, metric="cosine").fit(matrix)
    distances, _ = index.kneighbors(matrix)
    if distances.shape[1] > 1:
        distances = distances[:, 1:]  # drop the self-match
    return distances.mean(axis=1)


def fit_ood(embeddings: np.ndarray, k: int = DEFAULT_K) -> OODStats:
    """Compute ``D50``/``D90`` of the training kNN distances."""
    distances = knn_distances(embeddings, k=k)
    return OODStats(
        d50=float(np.percentile(distances, 50)),
        d90=float(np.percentile(distances, 90)),
        k=k,
    )


def fit_ood_template_holdout(
    pool_embeddings: np.ndarray,
    pool_template_ids: Sequence[str],
    holdout_embeddings: np.ndarray,
    holdout_template_ids: Sequence[str],
    k: int = DEFAULT_K,
    chunk_size: int = 128,
) -> tuple[OODStats, dict[str, float | int]]:
    """Calibrate D50/D90 on held-out rows whose own template is excluded.

    A duplicated training pool makes plain self-distances useless: every row's
    nearest neighbours are copies of its own template, so the 90th percentile
    sits far below the distance of a genuinely *new* sentence. For each held-out
    row we therefore drop every neighbour that shares its template and take the
    mean distance to the remaining ``k`` nearest rows. This measures "how far a
    new phrasing of a known failure mode lands", using only training-pool rows.

    Returns ``(stats, diagnostics)``; use the diagnostics in ``calibration.json``.
    """
    from sklearn.neighbors import NearestNeighbors

    pool = np.asarray(pool_embeddings, dtype=np.float32)
    holdout = np.asarray(holdout_embeddings, dtype=np.float32)
    pool_templates = np.asarray(list(pool_template_ids), dtype=object)
    if len(pool) != len(pool_templates):
        raise ValueError("pool embeddings and template ids must align")
    if len(holdout) != len(holdout_template_ids):
        raise ValueError("holdout embeddings and template ids must align")

    index = NearestNeighbors(n_neighbors=len(pool), metric="cosine").fit(pool)
    distances: list[float] = []
    for start in range(0, len(holdout), chunk_size):
        block = holdout[start : start + chunk_size]
        block_templates = list(holdout_template_ids)[start : start + chunk_size]
        neighbour_distances, neighbour_indices = index.kneighbors(block)
        for row_distances, row_indices, template in zip(
            neighbour_distances, neighbour_indices, block_templates
        ):
            different_template = row_distances[pool_templates[row_indices] != template]
            if different_template.size == 0:
                continue
            distances.append(float(np.mean(different_template[:k])))

    if not distances:
        raise ValueError("no cross-template neighbours found; cannot calibrate OOD")

    values = np.asarray(distances, dtype=float)
    stats = OODStats(
        d50=float(np.percentile(values, 50)),
        d90=float(np.percentile(values, 90)),
        k=k,
    )
    diagnostics: dict[str, float | int] = {
        "holdout_rows": int(values.size),
        "holdout_median": round(float(np.percentile(values, 50)), 6),
        "holdout_p90": round(float(np.percentile(values, 90)), 6),
        "holdout_p95": round(float(np.percentile(values, 95)), 6),
    }
    return stats, diagnostics


class EvidenceIndex:
    """Nearest training neighbours for a query embedding (kNN evidence)."""

    def __init__(self) -> None:
        self._index = None
        self.ids: tuple[str, ...] = ()
        self.texts: tuple[str, ...] = ()
        self.labels: tuple[str, ...] = ()
        self._embeddings: np.ndarray | None = None

    @property
    def fitted(self) -> bool:
        return self._index is not None

    def fit(
        self,
        embeddings: np.ndarray,
        ids: Sequence[str],
        texts: Sequence[str],
        labels: Sequence[str],
    ) -> "EvidenceIndex":
        from sklearn.neighbors import NearestNeighbors

        matrix = np.asarray(embeddings, dtype=np.float32)
        if len(matrix) != len(ids) or len(ids) != len(texts) or len(texts) != len(labels):
            raise ValueError("embeddings, ids, texts and labels must align")
        self._embeddings = matrix
        self.ids = tuple(str(i) for i in ids)
        self.texts = tuple(str(t) for t in texts)
        self.labels = tuple(str(l) for l in labels)
        self._index = NearestNeighbors(metric="cosine").fit(matrix)
        return self

    def query(self, vector: np.ndarray, k: int = DEFAULT_K) -> list[dict[str, Any]]:
        """Return ``k`` nearest training logs, nearest first."""
        if self._index is None:
            return []
        k = max(1, min(k, len(self.ids)))
        distances, indices = self._index.kneighbors(
            np.asarray(vector, dtype=np.float32).reshape(1, -1), n_neighbors=k
        )
        return [
            {
                "id": self.ids[int(idx)],
                "text": self.texts[int(idx)],
                "category": self.labels[int(idx)],
                "distance": round(float(dist), 6),
            }
            for dist, idx in zip(distances[0], indices[0])
        ]

    def ood_distance(self, vector: np.ndarray, k: int = DEFAULT_K) -> float:
        """Mean cosine distance to the ``k`` nearest training logs (self included if equal)."""
        neighbours = self.query(vector, k=k)
        if not neighbours:
            return 0.0
        return float(np.mean([n["distance"] for n in neighbours]))

    def save(self, directory) -> None:
        from pathlib import Path

        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        np.save(out / "evidence_embeddings.npy", self._embeddings)
        (out / "evidence_ids.json").write_text(
            __import__("json").dumps(
                {"ids": list(self.ids), "texts": list(self.texts), "labels": list(self.labels)}
            ),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, directory) -> "EvidenceIndex":
        import json
        from pathlib import Path

        src = Path(directory)
        payload = json.loads((src / "evidence_ids.json").read_text(encoding="utf-8"))
        index = cls()
        return index.fit(
            np.load(src / "evidence_embeddings.npy"),
            payload["ids"],
            payload["texts"],
            payload["labels"],
        )
