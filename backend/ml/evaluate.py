"""Evaluate the hybrid pipeline on the phrasing-B test split and unseen families.

Writes ``artifacts/metrics.json`` (served verbatim by the API) plus the plots the
Model Performance page renders. Every number is computed here; the gates are
reported as pass/fail and are **not** tuning targets.

Run:  python -m backend.ml.evaluate
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import (  # noqa: E402
    ABSTAIN_PROBABILITY,
    NOVELTY_SENSITIVITY_LEVELS,
    OOD_ABSTAIN_PROBABILITY,
    UNKNOWN_CATEGORY,
)
from app.ml.calibration import (  # noqa: E402
    brier_score,
    confidence_and_correct,
    ece_per_class,
    expected_calibration_error,
    negative_log_likelihood,
    reliability_bins,
    top_k_accuracy,
)
from app.ml.preprocess import preprocess  # noqa: E402
from app.ml.registry import build_pipeline, load_artifacts  # noqa: E402
from ml import config  # noqa: E402
from ml.baselines import ml_only, rule_only, score_predictions  # noqa: E402
from ml.dbscan_eval import evaluate_clusters  # noqa: E402
from ml.train import load_jsonl  # noqa: E402

GATES: dict[str, float] = {
    "dataset_size": 8_000,
    "accuracy": 0.85,
    "macro_f1": 0.80,
    "ece": 0.06,
    "unseen_abstain": 0.60,
}


def _percentiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0, "mean": 0.0}
    array = np.asarray(values, dtype=float)
    return {
        "p50": round(float(np.percentile(array, 50)), 3),
        "p95": round(float(np.percentile(array, 95)), 3),
        "mean": round(float(array.mean()), 3),
    }


def _thin(points: list[list[float]], limit: int = 40) -> list[list[float]]:
    if len(points) <= limit:
        return [[round(x, 5), round(y, 5)] for x, y in points]
    indices = np.linspace(0, len(points) - 1, limit).astype(int)
    return [[round(points[i][0], 5), round(points[i][1], 5)] for i in indices]


def _roc_pr(probabilities: np.ndarray, labels: np.ndarray, classes: list[str]) -> dict:
    from sklearn.metrics import auc, average_precision_score, precision_recall_curve, roc_curve

    output: dict[str, dict] = {}
    for index, name in enumerate(classes):
        truth = (labels == index).astype(int)
        if truth.sum() == 0:
            continue
        scores = probabilities[:, index]
        fpr, tpr, _ = roc_curve(truth, scores)
        precision, recall, _ = precision_recall_curve(truth, scores)
        output[name] = {
            "auc": round(float(auc(fpr, tpr)), 6),
            "average_precision": round(float(average_precision_score(truth, scores)), 6),
            "roc": _thin([[float(a), float(b)] for a, b in zip(fpr, tpr)]),
            "pr": _thin([[float(a), float(b)] for a, b in zip(recall, precision)]),
        }
    return output


def _confidence_histogram(confidences: np.ndarray, correct: np.ndarray, bins: int = 15) -> dict:
    edges = np.linspace(0.0, 1.0, bins + 1)
    hit = np.histogram(confidences[correct], bins=edges)[0]
    miss = np.histogram(confidences[~correct], bins=edges)[0]
    return {
        "edges": [round(float(edge), 4) for edge in edges],
        "correct": [int(value) for value in hit],
        "incorrect": [int(value) for value in miss],
    }


def _risk_coverage(
    confidences: np.ndarray, correct: np.ndarray, step: int = 2
) -> list[dict]:
    """Accuracy retained as the confidence threshold rises (all test rows)."""
    curve: list[dict] = []
    total = len(confidences)
    for threshold in range(0, 101, step):
        selected = confidences * 100.0 >= threshold
        count = int(selected.sum())
        curve.append(
            {
                "threshold": threshold,
                "coverage": round(count / total, 4) if total else 0.0,
                "answered": count,
                "accuracy": round(float(correct[selected].mean()), 4) if count else None,
            }
        )
    return curve


def _would_abstain(result, risk_threshold: float) -> bool:
    """Re-apply the v2 abstain policy at an arbitrary OOD strictness.

    Rule-settled logs bypass the gate (as they do in production), the probability
    floor is fixed, and only the OOD risk threshold varies.
    """
    if result.stage_used == "rule":
        return False
    if result.probability < ABSTAIN_PROBABILITY:
        return True
    return result.ood_risk > risk_threshold and result.probability < OOD_ABSTAIN_PROBABILITY


def _novelty_sensitivity(
    test_results: list, test_truth: list[str], unseen_results: list, unseen_records: list[dict]
) -> dict:
    """Trade-off curve for the Settings page: strictness vs coverage vs novelty."""
    levels: list[dict] = []
    total = len(test_results)
    for preset in NOVELTY_SENSITIVITY_LEVELS:
        threshold = float(preset["risk_threshold"])
        answered = [i for i, result in enumerate(test_results) if not _would_abstain(result, threshold)]
        correct = [test_results[i].category == test_truth[i] for i in answered]
        unseen_flags = [_would_abstain(result, threshold) for result in unseen_results]

        per_family: dict[str, float] = {}
        for family in sorted({record.get("family", "unknown") for record in unseen_records}):
            rows = [i for i, record in enumerate(unseen_records) if record.get("family") == family]
            per_family[family] = round(sum(1 for i in rows if unseen_flags[i]) / max(1, len(rows)), 4)

        levels.append(
            {
                "id": preset["id"],
                "label": preset["label"],
                "risk_threshold": threshold,
                "is_default": bool(preset["default"]),
                "test_abstain_rate": round(1.0 - len(answered) / total, 4) if total else 0.0,
                "test_coverage": round(len(answered) / total, 4) if total else 0.0,
                "test_answered": len(answered),
                "test_answered_accuracy": round(float(np.mean(correct)), 4) if correct else None,
                "unseen_abstain_rate": round(float(np.mean(unseen_flags)), 4),
                "unseen_by_family": per_family,
            }
        )
    return {
        "p_threshold": ABSTAIN_PROBABILITY,
        "ood_probability_cap": OOD_ABSTAIN_PROBABILITY,
        "default_id": next(p["id"] for p in NOVELTY_SENSITIVITY_LEVELS if p["default"]),
        "note": (
            "Evaluation only: the serving pipeline keeps the default level. "
            "Only the OOD risk threshold changes; the probability floor and the OOD probability cap are fixed."
        ),
        "levels": levels,
    }


def _plots(metrics: dict) -> list[str]:
    """Four PNGs for the Model Performance page (matplotlib, Agg backend)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    written: list[str] = []
    out_dir = config.PLOTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    labels = metrics["test"]["labels"]
    matrix = np.asarray(metrics["test"]["confusion_matrix"], dtype=float)

    fig, ax = plt.subplots(figsize=(8.5, 7))
    image = ax.imshow(matrix, cmap="Blues")
    ax.set_xticks(range(len(labels)), labels, rotation=45, ha="right", fontsize=8)
    ax.set_yticks(range(len(labels)), labels, fontsize=8)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("True")
    ax.set_title("Confusion matrix - hybrid pipeline (phrasing-B test)")
    for i in range(matrix.shape[0]):
        for j in range(matrix.shape[1]):
            if matrix[i, j]:
                ax.text(j, i, int(matrix[i, j]), ha="center", va="center", fontsize=7)
    fig.colorbar(image, ax=ax, fraction=0.046)
    fig.tight_layout()
    fig.savefig(out_dir / "confusion_matrix.png", dpi=150)
    plt.close(fig)
    written.append("confusion_matrix.png")

    fig, ax = plt.subplots(figsize=(7, 5))
    ax.plot([0, 1], [0, 1], "--", color="grey", label="perfect calibration")
    for key, label, colour in (
        ("calibrated", "calibrated probability", "#2563eb"),
        ("confidence", "blended confidence", "#f97316"),
    ):
        bins = [b for b in metrics["test"]["reliability"][key] if b["count"] > 0]
        ax.plot(
            [b["confidence"] for b in bins],
            [b["accuracy"] for b in bins],
            marker="o",
            color=colour,
            label=f"{label} (ECE {metrics['test']['ece'][key]:.3f})",
        )
    ax.set_xlabel("predicted confidence")
    ax.set_ylabel("observed accuracy")
    ax.set_title("Reliability diagram (both curves)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / "reliability.png", dpi=150)
    plt.close(fig)
    written.append("reliability.png")

    hist = metrics["test"]["confidence_histogram"]
    edges = np.asarray(hist["edges"])
    centres = (edges[:-1] + edges[1:]) / 2
    width = (edges[1] - edges[0]) * 0.9
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.bar(centres, hist["correct"], width=width, label="correct", color="#16a34a")
    ax.bar(
        centres,
        hist["incorrect"],
        width=width,
        bottom=hist["correct"],
        label="incorrect",
        color="#dc2626",
    )
    ax.set_xlabel("blended confidence")
    ax.set_ylabel("logs")
    ax.set_title("Confidence distribution (hybrid)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / "confidence_hist.png", dpi=150)
    plt.close(fig)
    written.append("confidence_hist.png")

    fig, ax = plt.subplots(figsize=(7, 5))
    for name, payload in metrics["test"]["roc_pr"].items():
        curve = np.asarray(payload["roc"])
        ax.plot(curve[:, 0], curve[:, 1], linewidth=1, label=f"{name} ({payload['auc']:.2f})")
    ax.plot([0, 1], [0, 1], "--", color="grey", linewidth=0.8)
    ax.set_xlabel("false positive rate")
    ax.set_ylabel("true positive rate")
    ax.set_title("One-vs-rest ROC (calibrated probabilities)")
    ax.legend(fontsize=6, loc="lower right")
    fig.tight_layout()
    fig.savefig(out_dir / "roc_pr.png", dpi=150)
    plt.close(fig)
    written.append("roc_pr.png")
    return written


def main() -> None:
    config.ensure_dirs()
    started = time.perf_counter()

    # Keep the pre-revision numbers so the before/after comparison stays visible.
    metrics_path = config.ARTIFACTS_DIR / "metrics.json"
    frozen_before: dict | None = None
    if metrics_path.exists():
        try:
            previous_metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            previous_metrics = None
        if previous_metrics:
            frozen_before = previous_metrics.get("v1_frozen_rule") or {
                key: value
                for key, value in previous_metrics.items()
                if key != "v1_frozen_rule"
            }

    stats = json.loads(config.STATS_FILE.read_text(encoding="utf-8"))
    test = load_jsonl(config.TEST_FILE)
    unseen = load_jsonl(config.UNSEEN_FILE)
    artifacts = load_artifacts()
    model = artifacts.model
    embedder = artifacts.embedder
    classes = list(model.classes)

    print(f"test={len(test)} unseen={len(unseen)} classes={len(classes)}")
    test_vectors = embedder.encode([preprocess(r["raw_text"]).normalized for r in test])
    unseen_vectors = embedder.encode([preprocess(r["raw_text"]).normalized for r in unseen])

    probabilities = np.asarray(model.predict_proba(test_vectors), dtype=float)
    name_to_index = {name: index for index, name in enumerate(classes)}
    y_true = np.asarray([name_to_index[r["category"]] for r in test], dtype=int)

    pipeline = build_pipeline(artifacts, explain=False)
    results = [
        pipeline.classify(
            record["raw_text"],
            level=record.get("level", "ERROR"),
            explain=False,
            vector=test_vectors[index],
        )
        for index, record in enumerate(test)
    ]
    hybrid_preds = [result.category for result in results]
    latencies = [result.latency_ms for result in results]
    truth = [record["category"] for record in test]

    accuracy = float(np.mean([p == t for p, t in zip(hybrid_preds, truth)]))
    from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

    all_labels = classes + [UNKNOWN_CATEGORY]
    precision, recall, f1, support = precision_recall_fscore_support(
        truth, hybrid_preds, labels=classes, zero_division=0
    )
    macro_f1 = float(np.mean(f1))
    matrix = confusion_matrix(truth, hybrid_preds, labels=all_labels)

    top3_calibrated = top_k_accuracy(probabilities, y_true, k=3)
    top3_hybrid = float(
        np.mean(
            [
                expected in [item["category"] for item in result.top3]
                for result, expected in zip(results, truth)
            ]
        )
    )

    ece_calibrated, bins_calibrated = expected_calibration_error(
        probabilities, y_true, n_bins=config.ECE_BINS
    )
    conf, correct = confidence_and_correct(probabilities, y_true)

    result_confidences = np.asarray([result.confidence / 100.0 for result in results], dtype=float)
    result_correct = np.asarray([p == t for p, t in zip(hybrid_preds, truth)], dtype=bool)

    # Blended confidence is only meaningful where the pipeline answered; an
    # abstention is reported separately, never mixed into the calibration curve.
    answered = np.asarray([not result.abstained for result in results], dtype=bool)
    answered_count = int(answered.sum())
    answered_confidences = result_confidences[answered]
    answered_correct = result_correct[answered]
    answered_truth = [truth[i] for i in range(len(truth)) if answered[i]]
    answered_preds = [hybrid_preds[i] for i in range(len(truth)) if answered[i]]
    bins_confidence = reliability_bins(answered_confidences, answered_correct, n_bins=config.ECE_BINS)
    ece_confidence = float(sum(b["share"] * b["gap"] for b in bins_confidence))
    answered_accuracy = float(answered_correct.mean()) if answered_count else 0.0
    answered_macro_f1 = (
        float(f1_score(answered_truth, answered_preds, average="macro", zero_division=0))
        if answered_count
        else 0.0
    )
    coverage = answered_count / len(results) if results else 0.0
    brier_confidence = (
        float(np.mean((answered_confidences - answered_correct) ** 2)) if answered_count else 0.0
    )

    metrics: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": {
            "stats": stats,
            "train_pool": len(load_jsonl(config.TRAIN_POOL_FILE)),
            "test": len(test),
            "unseen": len(unseen),
            "total": stats.get("total"),
        },
        "model": {
            "embedding_model": embedder.model_name,
            "classifier": "LogisticRegression",
            "calibration_method": model.method,
            "classes": classes,
            "n_pool": artifacts.calibration.get("n_pool"),
            "n_train": artifacts.calibration.get("n_train"),
            "n_val": artifacts.calibration.get("n_val"),
            "calibration_candidates": artifacts.calibration.get("candidates"),
            "ood": artifacts.calibration.get("ood"),
        },
        "test": {
            "n": len(test),
            "labels": all_labels,
            "accuracy": round(accuracy, 6),
            "macro_f1": round(macro_f1, 6),
            "top3_accuracy": round(float(top3_calibrated), 6),
            "top3_hybrid_accuracy": round(top3_hybrid, 6),
            "abstain_rate": round(float(np.mean([p == UNKNOWN_CATEGORY for p in hybrid_preds])), 6),
            "coverage": round(coverage, 6),
            "answered": {
                "n": answered_count,
                "accuracy": round(answered_accuracy, 6),
                "macro_f1": round(answered_macro_f1, 6),
                "scope": "non-abstained predictions only",
            },
            "per_class": [
                {
                    "category": name,
                    "precision": round(float(precision[i]), 6),
                    "recall": round(float(recall[i]), 6),
                    "f1": round(float(f1[i]), 6),
                    "support": int(support[i]),
                }
                for i, name in enumerate(classes)
            ],
            "confusion_matrix": matrix.tolist(),
            "ece": {
                "calibrated": round(float(ece_calibrated), 6),
                "calibrated_scope": "all test rows",
                "confidence": round(ece_confidence, 6),
                "confidence_scope": "answered (non-abstained) rows only",
                "confidence_rows": answered_count,
            },
            "ece_per_class": {
                name: round(value, 6)
                for name, value in ece_per_class(
                    probabilities, y_true, classes, config.ECE_BINS
                ).items()
            },
            "brier": {
                "calibrated": round(brier_score(probabilities, y_true), 6),
                "confidence": round(brier_confidence, 6),
                "confidence_scope": "answered (non-abstained) rows only",
            },
            "nll": round(negative_log_likelihood(probabilities, y_true), 6),
            "reliability": {"calibrated": bins_calibrated, "confidence": bins_confidence},
            "risk_coverage": _risk_coverage(result_confidences, result_correct),
            "confidence_histogram": _confidence_histogram(conf, correct, config.ECE_BINS),
            "roc_pr": _roc_pr(probabilities, y_true, classes),
            "latency_ms": _percentiles(latencies),
            "stage_usage": dict(sorted(Counter(r.stage_used for r in results).items())),
        },
        "unseen": {
            "n": len(unseen),
            "abstain_rate": None,
            "per_family": {},
        },
        "baselines": [],
        "dbscan": {},
        "llm_stage": {
            "provider": getattr(pipeline.llm, "name", "mock"),
            "labels_produced": int(sum(1 for r in results if r.llm_suggested)),
            "note": (
                "No LLM provider is configured in Phase 2, so Stage 4 never fabricates a label: "
                "abstained logs stay unknown_anomaly. A real provider arrives in Phase 7."
            ),
        },
    }

    texts = [record["raw_text"] for record in test]
    baseline_rows = [
        ("regex-only", score_predictions(rule_only(texts), truth, classes)),
        (
            "ml-only (calibrated argmax, no gate)",
            score_predictions(ml_only(probabilities, classes), truth, classes),
        ),
        ("hybrid (rules + ML + OOD gate + LLM)", score_predictions(hybrid_preds, truth, classes)),
    ]
    for name, scores in baseline_rows:
        metrics["baselines"].append({"name": name, **scores})

    unseen_results = [
        pipeline.classify(
            record["raw_text"],
            level=record.get("level", "ERROR"),
            explain=False,
            vector=unseen_vectors[index],
        )
        for index, record in enumerate(unseen)
    ]
    unseen_preds = [result.category for result in unseen_results]
    families = sorted({record.get("family", "unknown") for record in unseen})
    per_family: dict[str, dict] = {}
    for family in families:
        rows = [i for i, record in enumerate(unseen) if record.get("family") == family]
        abstained = sum(1 for i in rows if unseen_preds[i] == UNKNOWN_CATEGORY)
        per_family[family] = {
            "n": len(rows),
            "abstained": abstained,
            "abstain_rate": round(abstained / max(1, len(rows)), 6),
        }
    metrics["unseen"]["abstain_rate"] = round(
        float(np.mean([p == UNKNOWN_CATEGORY for p in unseen_preds])), 6
    )
    metrics["unseen"]["per_family"] = per_family
    metrics["unseen"]["latency_ms"] = _percentiles([r.latency_ms for r in unseen_results])
    metrics["novelty_sensitivity"] = _novelty_sensitivity(
        results, truth, unseen_results, unseen
    )

    # eps comes from the training-pool k-distance elbow, stored by train.py.
    dbscan_config = artifacts.calibration.get("dbscan", {})
    eps = float(dbscan_config.get("eps", config.DBSCAN_EPS))
    min_samples = int(dbscan_config.get("min_samples", config.DBSCAN_MIN_SAMPLES))
    metrics["dbscan"] = {
        "eps_source": dbscan_config.get("method", "config default"),
        "test": evaluate_clusters(test_vectors, truth, eps=eps, min_samples=min_samples),
        "unseen": evaluate_clusters(
            unseen_vectors, [r["true_category"] for r in unseen], eps=eps, min_samples=min_samples
        ),
    }

    reliability_sums = {
        key: round(sum(bin_["share"] for bin_ in metrics["test"]["reliability"][key]), 6)
        for key in ("calibrated", "confidence")
    }
    metrics["reliability_sums"] = reliability_sums
    metrics["v1_frozen_rule"] = frozen_before if frozen_before is not None else None
    metrics["revision"] = {
        "ood_calibration": artifacts.calibration.get("ood", {}).get("method"),
        "abstain_rule": "p < 0.35 or (r > 0.75 and p < 0.60)",
        "confidence_metrics_scope": "answered only",
        "dbscan_eps": eps,
        "dbscan_eps_method": dbscan_config.get("method"),
    }
    metrics["gates"] = {
        "dataset_size": {
            "target": f">= {GATES['dataset_size']}",
            "value": stats.get("total"),
            "passed": bool((stats.get("total") or 0) >= GATES["dataset_size"]),
        },
        "test_accuracy": {
            "target": f">= {GATES['accuracy']}",
            "value": round(accuracy, 6),
            "passed": accuracy >= GATES["accuracy"],
        },
        "test_macro_f1": {
            "target": f">= {GATES['macro_f1']}",
            "value": round(macro_f1, 6),
            "passed": macro_f1 >= GATES["macro_f1"],
        },
        "ece_calibrated": {
            "target": f"<= {GATES['ece']}",
            "value": round(float(ece_calibrated), 6),
            "passed": float(ece_calibrated) <= GATES["ece"],
        },
        "ece_confidence": {
            "target": f"<= {GATES['ece']}",
            "value": round(ece_confidence, 6),
            "passed": ece_confidence <= GATES["ece"],
        },
        "unseen_abstain": {
            "target": f">= {GATES['unseen_abstain']}",
            "value": metrics["unseen"]["abstain_rate"],
            "passed": metrics["unseen"]["abstain_rate"] >= GATES["unseen_abstain"],
            "note": (
                "Documented limitation: the v2 soft-OOD policy never vetoes a confident "
                "prediction, so unfamiliar logs classified with p >= 0.60 are accepted. "
                "See novelty_sensitivity for the strictness/coverage trade-off."
            ),
        },
        "reliability_bins_sum_to_one": {
            "target": "== 1.0 (both curves)",
            "value": reliability_sums,
            "passed": all(abs(value - 1.0) < 1e-6 for value in reliability_sums.values()),
        },
    }
    metrics["runtime_seconds"] = round(time.perf_counter() - started, 2)

    config.ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    metrics["plots"] = _plots(metrics)
    (config.ARTIFACTS_DIR / "metrics.json").write_text(
        json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    print("\n=== gates ===")
    for name, gate in metrics["gates"].items():
        status = "PASS" if gate["passed"] else "FAIL"
        print(f"{status:4} {name:32} value={gate['value']} target={gate['target']}")
    print(
        f"\naccuracy(all)={accuracy:.4f} macro-F1(all)={macro_f1:.4f} "
        f"accuracy(answered)={answered_accuracy:.4f} coverage={coverage:.4f} "
        f"ECE(calibrated)={ece_calibrated:.4f} ECE(confidence, answered)={ece_confidence:.4f} "
        f"unseen abstain={metrics['unseen']['abstain_rate']:.4f} eps={eps}"
    )
    print(f"wrote {config.ARTIFACTS_DIR / 'metrics.json'} in {metrics['runtime_seconds']:.1f}s")


if __name__ == "__main__":
    main()
