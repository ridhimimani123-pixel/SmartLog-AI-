from __future__ import annotations

import numpy as np

from app.ml.clustering import cluster_profile, reduce_2d, run_dbscan, select_eps


def _two_blobs(seed: int = 3) -> np.ndarray:
    """Two directionally separated blobs (cosine distance ignores magnitude)."""
    rng = np.random.default_rng(seed)
    left_centre = np.zeros(8)
    left_centre[0] = 1.0
    right_centre = np.zeros(8)
    right_centre[1] = 1.0
    left = left_centre + rng.normal(scale=0.01, size=(60, 8))
    right = right_centre + rng.normal(scale=0.01, size=(60, 8))
    return np.vstack([left, right]).astype(np.float32)


def test_select_eps_is_positive_and_data_driven() -> None:
    info = select_eps(_two_blobs(), min_samples=5)
    assert 0.0 < info["eps"] < 1.0
    assert info["min_samples"] == 5
    assert "training" in str(info["method"])


def test_select_eps_dedupes_templates_before_the_elbow() -> None:
    """Near-duplicate rows must not drag eps down to the duplicate scale."""
    rng = np.random.default_rng(11)
    centres = np.eye(6, 8, dtype=np.float32)
    rows = []
    templates = []
    for index, centre in enumerate(centres):
        for _ in range(20):
            rows.append(centre + rng.normal(scale=0.005, size=8).astype(np.float32))
            templates.append(f"t{index}")
    matrix = np.asarray(rows, dtype=np.float32)

    raw = select_eps(matrix, min_samples=5)
    deduped = select_eps(matrix, template_ids=templates, min_samples=5)

    assert deduped["space"] == "template_centroids"
    assert deduped["n_templates"] == 6
    assert raw["eps"] < 0.05  # duplicate scale
    assert deduped["eps"] > 0.3  # semantic scale between templates


def test_dbscan_separates_two_blobs() -> None:
    matrix = _two_blobs()
    result, labels = run_dbscan(matrix, eps=0.2, min_samples=5)
    assert result.n_clusters == 2
    assert result.noise_ratio < 0.1
    assert set(labels.tolist()) == {0, 1}


def test_cluster_profile_reports_dominant_category() -> None:
    labels = np.array([0, 0, 0, 1, 1, -1])
    categories = ["a", "a", "a", "b", "b", "a"]
    profile = cluster_profile(labels, categories)
    assert profile[0]["dominant_category"] == "a"
    assert profile[0]["purity"] == 1.0
    assert profile[1]["size"] == 2
    assert -1 not in profile


def test_reduce_2d_shape() -> None:
    reduced = reduce_2d(_two_blobs(), method="pca")
    assert reduced.shape == (120, 2)
