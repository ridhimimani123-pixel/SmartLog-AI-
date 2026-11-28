from __future__ import annotations

import numpy as np

from app.ml.calibration import (
    brier_score,
    confidence_and_correct,
    expected_calibration_error,
    negative_log_likelihood,
    reliability_bins,
    top_k_accuracy,
)


def test_perfect_predictions_have_zero_ece_and_brier() -> None:
    probs = np.eye(4)
    labels = np.arange(4)
    ece, bins = expected_calibration_error(probs, labels, n_bins=10)
    assert ece == 0.0
    assert brier_score(probs, labels) == 0.0
    assert negative_log_likelihood(probs, labels) < 1e-6
    assert sum(b["count"] for b in bins) == 4


def test_reliability_shares_sum_to_one() -> None:
    rng = np.random.default_rng(0)
    probs = rng.dirichlet(np.ones(5), size=200)
    labels = probs.argmax(axis=1)
    conf, correct = confidence_and_correct(probs, labels)
    bins = reliability_bins(conf, correct, n_bins=15)
    assert len(bins) == 15
    assert abs(sum(b["share"] for b in bins) - 1.0) < 1e-9
    assert sum(b["count"] for b in bins) == 200


def test_overconfidence_is_detected() -> None:
    # Always 0.99 confident, right half the time.
    probs = np.tile([0.99, 0.01], (100, 1))
    labels = np.array([0, 1] * 50)
    ece, _ = expected_calibration_error(probs, labels, n_bins=10)
    assert ece > 0.4


def test_confidence_of_last_bin_includes_one() -> None:
    bins = reliability_bins(np.ones(5), np.ones(5, dtype=bool), n_bins=5)
    assert bins[-1]["count"] == 5


def test_top_k_accuracy() -> None:
    probs = np.array([[0.7, 0.2, 0.1], [0.4, 0.35, 0.25]])
    labels = np.array([0, 2])
    assert top_k_accuracy(probs, labels, k=1) == 0.5
    assert top_k_accuracy(probs, labels, k=2) == 0.5
    assert top_k_accuracy(probs, labels, k=3) == 1.0


def test_alignment_validation() -> None:
    try:
        confidence_and_correct(np.eye(3), np.array([0, 1]))
    except ValueError as exc:
        assert "align" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")
