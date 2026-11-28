"""Stage 3 quality on held-out data: does DBSCAN find real structure?

ARI/NMI are computed against the true categories on the test split (clustering is
unsupervised; DBSCAN never sees the labels). The unseen split checks how much of
the novel vocabulary is treated as noise, which is what the abstain path relies
on.

Run standalone:  python -m backend.ml.dbscan_eval
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ml.clustering import cluster_profile, run_dbscan  # noqa: E402
from ml import config  # noqa: E402


def evaluate_clusters(
    embeddings: np.ndarray,
    truth: list[str],
    *,
    eps: float = config.DBSCAN_EPS,
    min_samples: int = config.DBSCAN_MIN_SAMPLES,
) -> dict:
    from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

    result, labels = run_dbscan(embeddings, eps=eps, min_samples=min_samples)
    profile = cluster_profile(labels, truth)
    labelled = labels != -1

    ari = float(adjusted_rand_score(truth, labels)) if labelled.any() else 0.0
    nmi = float(normalized_mutual_info_score(truth, labels)) if labelled.any() else 0.0
    purity = (
        float(np.mean([profile[int(label)]["purity"] for label in labels[labelled]]))
        if labelled.any()
        else 0.0
    )
    return {
        **result.to_dict(),
        "ari": round(ari, 4),
        "nmi": round(nmi, 4),
        "mean_cluster_purity": round(purity, 4),
        "clusters": {
            str(cluster_id): payload for cluster_id, payload in sorted(profile.items())
        },
    }


def main() -> None:
    from app.ml.embedder import Embedder
    from app.ml.preprocess import preprocess
    from ml.train import load_jsonl

    artifacts = config.ARTIFACTS_DIR
    embedder = Embedder(cache_dir=artifacts / "embedding_cache")
    calibration_path = artifacts / "calibration.json"
    calibration = (
        json.loads(calibration_path.read_text(encoding="utf-8"))
        if calibration_path.exists()
        else {}
    )
    eps = float(calibration.get("dbscan", {}).get("eps", config.DBSCAN_EPS))
    min_samples = int(calibration.get("dbscan", {}).get("min_samples", config.DBSCAN_MIN_SAMPLES))

    test = load_jsonl(config.TEST_FILE)
    unseen = load_jsonl(config.UNSEEN_FILE)
    test_vectors = embedder.encode([preprocess(r["raw_text"]).normalized for r in test])
    unseen_vectors = embedder.encode([preprocess(r["raw_text"]).normalized for r in unseen])

    payload = {
        "eps": eps,
        "min_samples": min_samples,
        "eps_source": calibration.get("dbscan", {}).get("method", "config default"),
        "test": evaluate_clusters(
            test_vectors, [r["category"] for r in test], eps=eps, min_samples=min_samples
        ),
        "unseen": evaluate_clusters(
            unseen_vectors, [r["true_category"] for r in unseen], eps=eps, min_samples=min_samples
        ),
    }
    out = artifacts / "dbscan_eval.json"
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
