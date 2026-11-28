from __future__ import annotations

import numpy as np
import pytest

from app.ml.confidence import band_for, blend_confidence, normalized_entropy
from app.ml.ood import OODStats, fit_ood_template_holdout

OOD = OODStats(d50=0.10, d90=0.30)


def _probs(**overrides: float) -> np.ndarray:
    values = {
        "database_error": 0.01,
        "api_failure": 0.01,
        "login_failure": 0.01,
        "payment_issue": 0.01,
        "security_alert": 0.01,
        "resource_usage": 0.01,
        "workflow_error": 0.01,
        "user_action": 0.92,
    }
    values.update(overrides)
    return np.asarray(list(values.values()))


def test_confident_prediction_is_high_band() -> None:
    breakdown = blend_confidence(_probs(), 0.10, OOD)
    assert breakdown.score >= 85.0
    assert breakdown.band == "high"
    assert not breakdown.abstained
    assert breakdown.probability == 0.92


def test_uniform_distribution_abstains() -> None:
    breakdown = blend_confidence(np.full(8, 1 / 8), 0.10, OOD)
    assert breakdown.abstained
    assert breakdown.band == "low"
    assert breakdown.score < 60.0


def test_low_probability_abstains_even_when_in_distribution() -> None:
    probs = np.full(8, 0.10)
    probs[0] = 0.30
    breakdown = blend_confidence(probs, 0.10, OOD)
    assert breakdown.abstained
    assert any("probability" in reason for reason in breakdown.reasons)


def test_high_ood_with_confident_prediction_is_not_vetoed() -> None:
    breakdown = blend_confidence(_probs(), 0.45, OOD)
    assert breakdown.ood_risk == 1.0
    assert not breakdown.abstained
    assert any("flagged for review" in reason for reason in breakdown.reasons)


def test_high_ood_with_moderate_probability_abstains() -> None:
    probs = np.full(8, 0.07)
    probs[0] = 0.51
    breakdown = blend_confidence(probs, 0.45, OOD)
    assert breakdown.ood_risk == 1.0
    assert 0.35 <= breakdown.probability < 0.60
    assert breakdown.abstained
    assert any("OOD" in reason for reason in breakdown.reasons)


def test_ood_risk_is_clipped() -> None:
    assert OOD.risk(0.0) == 0.0
    assert OOD.risk(0.20) == pytest.approx(0.5)
    assert OOD.risk(9.0) == 1.0


def test_score_is_bounded_and_monotone_in_probability() -> None:
    low = blend_confidence(_probs(user_action=0.55, api_failure=0.20), 0.10, OOD).score
    high = blend_confidence(_probs(user_action=0.90, api_failure=0.03), 0.10, OOD).score
    assert 0.0 <= low <= 100.0
    assert 0.0 <= high <= 100.0
    assert high > low


def test_force_index_changes_probability_term() -> None:
    probs = _probs(user_action=0.60, api_failure=0.30)
    breakdown = blend_confidence(probs, 0.10, OOD, index=1)
    assert breakdown.predicted_index == 1
    assert breakdown.probability == 0.30
    assert breakdown.margin == 0.0


def test_entropy_scale() -> None:
    assert normalized_entropy([1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]) == 0.0
    assert abs(normalized_entropy(np.full(8, 1 / 8)) - 1.0) < 1e-9


def test_template_holdout_excludes_same_template_neighbours() -> None:
    pool = np.array(
        [
            [1.0, 0.0],
            [0.99, 0.01],
            [0.0, 1.0],
        ],
        dtype=np.float32,
    )
    holdout = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32)
    stats, diagnostics = fit_ood_template_holdout(
        pool, ["A", "A", "B"], holdout, ["A", "B"], k=1
    )
    # Each holdout row must look past its own template to the other one.
    assert stats.d50 > 0.5
    assert diagnostics["holdout_rows"] == 2


def test_band_thresholds() -> None:
    assert band_for(85.0) == "high"
    assert band_for(84.9) == "medium"
    assert band_for(60.0) == "medium"
    assert band_for(59.9) == "low"
