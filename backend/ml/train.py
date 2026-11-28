"""Train Stage 2 and write every artifact the serving pipeline needs.

Split discipline (matters for honesty):

* the 8,000-row training pool is split 80/20, stratified, seed 42;
* sigmoid vs isotonic calibration is chosen on the 20 % *validation* split,
  using the same out-of-sample rules for both candidates;
* the winning method is then refit on the full pool (validation is not test);
* ``logs_test.jsonl`` and ``logs_unseen.jsonl`` are never read here.

Run:  python -m backend.ml.train   (from the project root)
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import TRAINABLE_CATEGORIES  # noqa: E402
from app.ml.calibration import expected_calibration_error  # noqa: E402
from app.ml.classifier import (  # noqa: E402
    TrainedModel,
    fit_base_model,
    fit_calibrated,
    save_model,
)
from app.ml.clustering import select_eps  # noqa: E402
from app.ml.embedder import Embedder  # noqa: E402
from app.ml.ood import fit_ood_template_holdout  # noqa: E402
from app.ml.preprocess import preprocess  # noqa: E402
from ml import config  # noqa: E402

CALIBRATION_METHODS: tuple[str, ...] = ("sigmoid", "isotonic")


def load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def stratified_split(records: list[dict], test_size: float, seed: int) -> tuple[list[dict], list[dict]]:
    from sklearn.model_selection import train_test_split

    labels = [record["category"] for record in records]
    indices = np.arange(len(records))
    train_idx, val_idx = train_test_split(
        indices, test_size=test_size, random_state=seed, stratify=labels
    )
    return [records[i] for i in train_idx], [records[i] for i in val_idx]


def _normalized(records: list[dict]) -> list[str]:
    return [preprocess(record["raw_text"]).normalized for record in records]


def template_key(record: dict) -> str:
    """Group rows by generator template, falling back to identical normalized text."""
    explicit = record.get("template_id")
    if explicit:
        return str(explicit)
    return preprocess(record["raw_text"]).normalized


def main() -> None:
    config.ensure_dirs()
    started = time.perf_counter()

    if not config.TRAIN_POOL_FILE.exists():
        raise SystemExit(
            f"{config.TRAIN_POOL_FILE} not found - run `python -m backend.ml.generate_dataset` first"
        )

    pool = load_jsonl(config.TRAIN_POOL_FILE)
    unexpected = {r["category"] for r in pool} - set(TRAINABLE_CATEGORIES)
    if unexpected:
        raise SystemExit(f"unexpected categories in the training pool: {sorted(unexpected)}")

    train_records, val_records = stratified_split(pool, config.TEST_SIZE, config.SEED)
    print(f"pool={len(pool)} train={len(train_records)} val={len(val_records)}")

    embedder = Embedder(cache_dir=config.ARTIFACTS_DIR / "embedding_cache")
    print(f"embedding with {embedder.model_name} (this may download ~90 MB on first run)")
    t0 = time.perf_counter()
    pool_vectors = embedder.encode(_normalized(pool))
    train_vectors = embedder.encode(_normalized(train_records))
    val_vectors = embedder.encode(_normalized(val_records))
    print(f"embedded in {time.perf_counter() - t0:.1f}s -> shape {pool_vectors.shape}")

    train_labels = np.asarray([record["category"] for record in train_records], dtype=object)
    val_labels = np.asarray([record["category"] for record in val_records], dtype=object)
    pool_labels = np.asarray([record["category"] for record in pool], dtype=object)

    base = fit_base_model(train_vectors, train_labels)
    print(f"base logistic regression trained on {len(train_records)} rows")

    candidates: dict[str, dict[str, float]] = {}
    fitted: dict[str, object] = {}
    for method in CALIBRATION_METHODS:
        calibrator = fit_calibrated(base, train_vectors, train_labels, method=method)
        probs = np.asarray(calibrator.predict_proba(val_vectors), dtype=float)
        classes = list(calibrator.classes_)
        label_index = np.asarray([classes.index(label) for label in val_labels])
        ece, _ = expected_calibration_error(probs, label_index, n_bins=config.ECE_BINS)
        accuracy = float(np.mean(np.asarray(classes)[probs.argmax(axis=1)] == val_labels))
        candidates[method] = {
            "validation_ece": round(float(ece), 6),
            "validation_accuracy": round(accuracy, 6),
        }
        fitted[method] = calibrator
        print(f"  {method:<9} val ECE={ece:.4f} accuracy={accuracy:.4f}")

    # Lower validation ECE wins; ties go to the smoother sigmoid.
    chosen = min(CALIBRATION_METHODS, key=lambda m: (candidates[m]["validation_ece"], m != "sigmoid"))
    print(f"selected calibration: {chosen}")

    final_base = fit_base_model(pool_vectors, pool_labels)
    final_calibrated = fit_calibrated(final_base, pool_vectors, pool_labels, method=chosen)
    model = TrainedModel(
        base=final_base,
        calibrated=final_calibrated,
        classes=tuple(str(c) for c in final_calibrated.classes_),
        method=chosen,
    )
    save_model(model, config.ARTIFACTS_DIR / "classifier.joblib", config.ARTIFACTS_DIR / "calibrator.joblib")

    # OOD calibration v2: 5-NN distances on the validation split with every
    # neighbour from the same template removed. Only training-pool rows are used;
    # the test split and the unseen families are never read in training.
    pool_templates = [template_key(record) for record in pool]
    val_templates = [template_key(record) for record in val_records]
    ood, ood_diagnostics = fit_ood_template_holdout(
        pool_vectors, pool_templates, val_vectors, val_templates, k=config.KNN_K
    )
    print(
        f"OOD (template-held-out): D50={ood.d50:.4f} D90={ood.d90:.4f} "
        f"from {ood_diagnostics['holdout_rows']} validation rows"
    )

    # DBSCAN eps from the k-distance elbow of the training embeddings only.
    # Templates are collapsed to one centroid each first, otherwise the elbow
    # sits at the near-duplicate scale (~0.02) instead of the semantic scale.
    dbscan_selection = select_eps(
        pool_vectors,
        template_ids=pool_templates,
        min_samples=config.DBSCAN_MIN_SAMPLES,
    )
    print(
        f"DBSCAN eps from training k-distance elbow: {dbscan_selection['eps']} "
        f"({dbscan_selection['n_templates']} template centroids)"
    )

    np.save(config.ARTIFACTS_DIR / "embeddings_train.npy", pool_vectors)
    np.save(config.ARTIFACTS_DIR / "train_labels.npy", pool_labels)
    np.save(config.ARTIFACTS_DIR / "train_ids.npy", np.asarray([r["id"] for r in pool], dtype=object))

    calibration_payload = {
        "method": chosen,
        "selection_rule": "lowest ECE on the held-out validation split; ties -> sigmoid",
        "candidates": candidates,
        "ood": {
            **ood.to_dict(),
            "method": (
                "validation-split 5-NN distances to the training pool, "
                "excluding neighbours that share the template_id"
            ),
            **ood_diagnostics,
        },
        "dbscan": dbscan_selection,
        "embedding_model": embedder.model_name,
        "n_pool": len(pool),
        "n_train": len(train_records),
        "n_val": len(val_records),
        "seed": config.SEED,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    config.ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (config.ARTIFACTS_DIR / "calibration.json").write_text(
        json.dumps(calibration_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    print(
        f"\nwrote artifacts to {config.ARTIFACTS_DIR} "
        f"({time.perf_counter() - started:.1f}s total)\n"
        f"OOD percentiles: D50={ood.d50:.4f} D90={ood.d90:.4f}"
        f" | DBSCAN eps={dbscan_selection['eps']}"
    )


if __name__ == "__main__":
    main()
