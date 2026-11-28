"""Baseline comparisons for the Model Performance page.

Every row is measured on the same test split, so the lift of the hybrid pipeline
over regex-only and over uncalibrated ML is a real difference, not a mock.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np

from app.core.constants import UNKNOWN_CATEGORY
from app.ml.rules import match_rule

__all__ = ["rule_only", "ml_only", "hybrid_predictions", "score_predictions"]


def rule_only(texts: Sequence[str]) -> list[str]:
    """Regex pack with an abstain fallback when no rule fires."""
    predictions: list[str] = []
    for text in texts:
        match = match_rule(text)
        predictions.append(match.category if match is not None else UNKNOWN_CATEGORY)
    return predictions


def ml_only(probabilities: np.ndarray, classes: Sequence[str]) -> list[str]:
    """Calibrated argmax with no OOD gate and no rules."""
    probs = np.asarray(probabilities, dtype=float)
    names = np.asarray(list(classes), dtype=object)
    return [str(name) for name in names[probs.argmax(axis=1)]]


def hybrid_predictions(pipeline, records: Sequence[dict]) -> tuple[list[str], list[float]]:
    """Run the real hybrid pipeline (rules + model + OOD gate + LLM fallback)."""
    predictions: list[str] = []
    latencies: list[float] = []
    for record in records:
        result = pipeline.classify(
            record["raw_text"], level=record.get("level", "ERROR"), explain=False
        )
        predictions.append(result.category)
        latencies.append(result.latency_ms)
    return predictions, latencies


def score_predictions(
    predictions: Sequence[str],
    truth: Sequence[str],
    labels: Sequence[str],
) -> dict[str, Any]:
    from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

    predicted = list(predictions)
    actual = list(truth)
    # Restrict the macro average to the eight trained categories so every
    # baseline is scored exactly like the acceptance gate (an abstention is a
    # wrong answer, not a ninth class).
    label_list = list(labels)
    return {
        "accuracy": round(float(accuracy_score(actual, predicted)), 6),
        "macro_f1": round(
            float(
                f1_score(actual, predicted, labels=label_list, average="macro", zero_division=0)
            ),
            6,
        ),
        "macro_precision": round(
            float(
                precision_score(
                    actual, predicted, labels=label_list, average="macro", zero_division=0
                )
            ),
            6,
        ),
        "macro_recall": round(
            float(
                recall_score(
                    actual, predicted, labels=label_list, average="macro", zero_division=0
                )
            ),
            6,
        ),
        "coverage": round(
            float(np.mean([p in set(labels) for p in predicted])), 6
        ),
        "n": len(actual),
    }
