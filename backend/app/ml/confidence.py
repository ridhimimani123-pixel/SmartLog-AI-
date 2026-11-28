"""The confidence score: a closed-form, inspectable blend.

``confidence = 100 · p^0.55 · (0.5 + 0.5·m)^0.20 · (1 − H)^0.15 · (1 − 0.9·r)^0.10``

Every factor is returned alongside the score so the UI can show *why* a log is
trusted (or not). Weights live in ``app.core.constants`` so the dashboard reads
exactly the numbers used at inference time.

Abstain policy (v2, after the first evaluation): ``p < 0.35`` **or**
``r > 0.75 and p < 0.60``. OOD risk stays in the score as a penalty and still
requires human review, but it can no longer veto a confident classification.
The v1 rule (``r > 0.75`` alone) is preserved in ``metrics.json`` under
``v1_frozen_rule`` for the before/after comparison.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from app.core.constants import (
    ABSTAIN_PROBABILITY,
    BAND_HIGH_MIN,
    BAND_MEDIUM_MIN,
    CONFIDENCE_WEIGHTS,
    OOD_ABSTAIN_PROBABILITY,
    OOD_ABSTAIN_RISK,
)

__all__ = [
    "ConfidenceBreakdown",
    "normalized_entropy",
    "band_for",
    "blend_confidence",
    "BAND_ORDER",
]

BAND_ORDER: dict[str, int] = {"low": 0, "medium": 1, "high": 2}


@dataclass(frozen=True)
class ConfidenceBreakdown:
    probability: float
    margin: float
    entropy: float
    ood_distance: float
    ood_risk: float
    score: float
    band: str
    abstained: bool
    predicted_index: int
    reasons: tuple[str, ...] = ()
    factors: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "probability": round(self.probability, 6),
            "margin": round(self.margin, 6),
            "entropy": round(self.entropy, 6),
            "ood_distance": round(self.ood_distance, 6),
            "ood_risk": round(self.ood_risk, 6),
            "score": round(self.score, 4),
            "band": self.band,
            "abstained": self.abstained,
            "predicted_index": self.predicted_index,
            "reasons": list(self.reasons),
            "factors": {k: round(v, 6) for k, v in self.factors.items()},
        }


def normalized_entropy(probabilities: Sequence[float] | np.ndarray) -> float:
    """Shannon entropy divided by ``ln K``; 0 = certain, 1 = uniform."""
    probs = np.asarray(probabilities, dtype=float).ravel()
    probs = probs[probs > 0.0]
    if probs.size <= 1:
        return 0.0
    entropy = float(-np.sum(probs * np.log(probs)))
    # K is the full class count, not just the non-zero entries.
    total = len(np.asarray(probabilities).ravel())
    normaliser = np.log(max(total, 2))
    return float(np.clip(entropy / normaliser, 0.0, 1.0))


def band_for(score: float) -> str:
    """High >= 85, Medium 60-85, Low < 60."""
    if score >= BAND_HIGH_MIN:
        return "high"
    if score >= BAND_MEDIUM_MIN:
        return "medium"
    return "low"


def blend_confidence(
    probabilities: Sequence[float] | np.ndarray,
    ood_distance: float,
    ood,
    *,
    index: int | None = None,
    abstain_risk: float = OOD_ABSTAIN_RISK,
    abstain_probability: float = ABSTAIN_PROBABILITY,
    ood_abstain_probability: float = OOD_ABSTAIN_PROBABILITY,
) -> ConfidenceBreakdown:
    """Blend probability, margin, entropy and OOD risk into one score.

    ``index`` forces the score to be computed for a specific class (used when a
    high-specificity rule supplies the label); otherwise the argmax is used.
    """
    probs = np.asarray(probabilities, dtype=float).ravel()
    if probs.size < 2:
        raise ValueError("need at least two class probabilities")

    if index is None:
        chosen = int(np.argmax(probs))
    else:
        chosen = int(index)
    others = np.delete(probs, chosen)
    probability = float(probs[chosen])
    margin = float(max(0.0, probability - float(np.max(others, initial=0.0))))
    entropy = normalized_entropy(probs)
    risk = float(ood.risk(ood_distance))

    weights = CONFIDENCE_WEIGHTS
    factors = {
        "probability": probability ** weights["probability"],
        "margin": (0.5 + 0.5 * margin) ** weights["margin"],
        "entropy": (1.0 - entropy) ** weights["entropy"],
        "ood": (1.0 - 0.9 * risk) ** weights["ood"],
    }
    score = float(np.clip(100.0 * np.prod(list(factors.values())), 0.0, 100.0))

    reasons: list[str] = []
    abstained = False
    if risk > abstain_risk and probability < ood_abstain_probability:
        abstained = True
        reasons.append(
            f"OOD risk {risk:.2f} exceeds {abstain_risk:.2f} and top-1 probability "
            f"{probability:.2f} is below {ood_abstain_probability:.2f} "
            "(unfamiliar log the model is not confident about)"
        )
    elif risk > abstain_risk:
        reasons.append(
            f"OOD risk {risk:.2f} is high, but probability {probability:.2f} is confident enough "
            f"({ood_abstain_probability:.2f}) to answer; flagged for review"
        )
    if probability < abstain_probability:
        abstained = True
        reasons.append(
            f"top-1 probability {probability:.2f} below {abstain_probability:.2f} (model is unsure)"
        )
    if not abstained and entropy > 0.7:
        reasons.append(f"high entropy {entropy:.2f}: classes are close together")

    band = "low" if abstained else band_for(score)
    return ConfidenceBreakdown(
        probability=probability,
        margin=margin,
        entropy=entropy,
        ood_distance=float(ood_distance),
        ood_risk=risk,
        score=score,
        band=band,
        abstained=abstained,
        predicted_index=chosen,
        reasons=tuple(reasons),
        factors=factors,
    )
