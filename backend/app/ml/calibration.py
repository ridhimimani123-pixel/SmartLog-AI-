"""Calibration and ranking metrics used by ``train.py`` and ``evaluate.py``.

Everything here is computed from real predictions; nothing is hard-coded. The
same functions are applied twice: once to the calibrated class probability and
once to the final blended confidence, so both curves can be plotted honestly.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np

__all__ = [
    "confidence_and_correct",
    "reliability_bins",
    "expected_calibration_error",
    "brier_score",
    "negative_log_likelihood",
    "top_k_accuracy",
    "ece_per_class",
]

EPS = 1e-12


def confidence_and_correct(
    probabilities: np.ndarray, labels: Sequence[int] | np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(top-1 probability, is_correct)`` for each row."""
    probs = np.asarray(probabilities, dtype=float)
    truth = np.asarray(labels, dtype=int)
    if probs.ndim != 2:
        raise ValueError("probabilities must be 2-D (n_samples, n_classes)")
    if len(probs) != len(truth):
        raise ValueError("probabilities and labels must align")
    predicted = probs.argmax(axis=1)
    return probs[np.arange(len(probs)), predicted], predicted == truth


def reliability_bins(
    confidences: np.ndarray, correct: np.ndarray, n_bins: int = 15
) -> list[dict[str, float]]:
    """Equal-width reliability bins; ``share`` across bins sums to 1."""
    conf = np.clip(np.asarray(confidences, dtype=float), 0.0, 1.0)
    hit = np.asarray(correct, dtype=bool)
    if len(conf) != len(hit):
        raise ValueError("confidences and correctness must align")
    total = len(conf)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins: list[dict[str, float]] = []
    for i in range(n_bins):
        lower, upper = float(edges[i]), float(edges[i + 1])
        # Last bin is closed on the right so confidence == 1.0 is counted.
        if i == n_bins - 1:
            mask = (conf >= lower) & (conf <= upper)
        else:
            mask = (conf >= lower) & (conf < upper)
        count = int(mask.sum())
        avg_conf = float(conf[mask].mean()) if count else 0.0
        accuracy = float(hit[mask].mean()) if count else 0.0
        bins.append(
            {
                "lower": round(lower, 4),
                "upper": round(upper, 4),
                "count": count,
                "share": (count / total) if total else 0.0,
                "confidence": avg_conf,
                "accuracy": accuracy,
                "gap": abs(accuracy - avg_conf) if count else 0.0,
            }
        )
    return bins


def expected_calibration_error(
    probabilities: np.ndarray,
    labels: Sequence[int] | np.ndarray,
    n_bins: int = 15,
) -> tuple[float, list[dict[str, float]]]:
    """ECE over top-1 confidence bins, plus the bins themselves."""
    conf, correct = confidence_and_correct(probabilities, labels)
    bins = reliability_bins(conf, correct, n_bins=n_bins)
    ece = float(sum(b["share"] * b["gap"] for b in bins))
    return ece, bins


def brier_score(probabilities: np.ndarray, labels: Sequence[int] | np.ndarray) -> float:
    """Multiclass Brier: mean squared error across all class probabilities."""
    probs = np.asarray(probabilities, dtype=float)
    truth = np.asarray(labels, dtype=int)
    one_hot = np.zeros_like(probs)
    one_hot[np.arange(len(probs)), truth] = 1.0
    return float(np.mean(np.sum((probs - one_hot) ** 2, axis=1)))


def negative_log_likelihood(
    probabilities: np.ndarray, labels: Sequence[int] | np.ndarray
) -> float:
    probs = np.asarray(probabilities, dtype=float)
    truth = np.asarray(labels, dtype=int)
    picked = probs[np.arange(len(probs)), truth]
    return float(-np.mean(np.log(np.clip(picked, EPS, 1.0))))


def top_k_accuracy(
    probabilities: np.ndarray, labels: Sequence[int] | np.ndarray, k: int = 3
) -> float:
    probs = np.asarray(probabilities, dtype=float)
    truth = np.asarray(labels, dtype=int)
    k = max(1, min(k, probs.shape[1]))
    top = np.argsort(probs, axis=1)[:, -k:]
    return float(np.mean([truth[i] in top[i] for i in range(len(truth))]))


def ece_per_class(
    probabilities: np.ndarray,
    labels: Sequence[int] | np.ndarray,
    classes: Sequence[str],
    n_bins: int = 15,
) -> dict[str, float]:
    """One-vs-rest ECE per class (uses the class probability as confidence)."""
    probs = np.asarray(probabilities, dtype=float)
    truth = np.asarray(labels, dtype=int)
    out: dict[str, float] = {}
    for index, name in enumerate(classes):
        conf = probs[:, index]
        correct = truth == index
        bins = reliability_bins(conf, correct, n_bins=n_bins)
        out[name] = float(sum(b["share"] * b["gap"] for b in bins))
    return out
