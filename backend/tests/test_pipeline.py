from __future__ import annotations

import numpy as np
import pytest

from app.core.constants import (
    ABSTAIN_PROBABILITY,
    MODEL_DECISION_PROBABILITY,
    UNKNOWN_CATEGORY,
)
from app.ml.pipeline import HybridPipeline, LLMSuggestion


class _StubLLM:
    name = "stub"

    def __init__(self, category: str = "security_alert", confidence: float = 0.9) -> None:
        self.category = category
        self.confidence = confidence

    def suggest(self, text: str, candidates) -> LLMSuggestion | None:
        if self.category not in candidates:
            return None
        return LLMSuggestion(self.category, self.confidence, "stub rationale")


def test_level_fallback_returns_full_result(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("routine housekeeping finished", level="INFO")
    # No rule matched and the model is unsure, so the declared level decides.
    assert result.probability < ABSTAIN_PROBABILITY
    assert result.category == "Normal"
    assert result.stage_used == "level"
    assert 0.0 <= result.confidence <= 100.0
    assert len(result.top3) == 3
    assert result.top3[0]["category"] == "workflow_error"
    assert result.severity in {"Low", "Medium", "High", "Critical"}
    assert [trace.stage for trace in result.trail][:3] == ["stage0", "stage1", "stage2"]
    assert result.similar, "kNN evidence should be attached"
    assert result.to_dict()["category"] == result.category


def test_rule_short_circuits_with_model_agreement(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("deadlock detected while updating invoice rows")
    assert result.rule is not None
    assert result.rule["rule_id"] == "db-deadlock"
    assert result.category == "database_error"
    assert result.stage_used == "rule"


def test_confident_model_is_used_before_the_level(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("apifault upstream common service log line alpha", level="INFO")
    assert result.probability >= MODEL_DECISION_PROBABILITY
    assert result.stage_used == "model"
    assert result.category == "api_failure"
    assert result.rule is None
    # Severity is unchanged: the model may name the category, but an INFO line
    # is still never Medium or higher.
    assert result.severity == "Low"


def test_low_confidence_model_falls_back_to_the_level(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("routine housekeeping finished", level="WARN")
    assert result.probability < ABSTAIN_PROBABILITY
    assert result.stage_used == "level"
    assert result.category == "Warning"


def test_model_below_the_decision_probability_defers_to_the_level(
    tiny_pipeline: HybridPipeline,
) -> None:
    # Above the abstain floor but below the decision threshold: not an answer.
    result = tiny_pipeline.classify("apifault common", level="WARN")
    assert ABSTAIN_PROBABILITY <= result.probability < MODEL_DECISION_PROBABILITY
    assert result.stage_used == "level"
    assert result.category == "Warning"


def test_low_confidence_model_without_a_level_abstains(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("unfamiliar subsystem chatter")
    assert result.probability < ABSTAIN_PROBABILITY
    assert result.stage_used == "abstain"
    assert result.category == UNKNOWN_CATEGORY


def test_unfamiliar_log_abstains(tiny_pipeline: HybridPipeline) -> None:
    # No rule *and* no declared level: this is the only Unknown Anomaly path.
    result = tiny_pipeline.classify("zqx wvu tsr plok mno")
    assert result.abstained
    assert result.category == UNKNOWN_CATEGORY
    assert result.band == "low"
    assert result.stage_used in {"abstain", "llm"}


def test_llm_fallback_is_never_high_confidence(tiny_pipeline: HybridPipeline) -> None:
    tiny_pipeline.llm = _StubLLM(category="security_alert", confidence=0.95)
    result = tiny_pipeline.classify("zqx wvu tsr plok mno")
    assert result.stage_used == "llm"
    assert result.llm_suggested
    assert result.needs_review
    assert result.band in {"low", "medium"}


def test_low_confidence_llm_suggestion_is_rejected(tiny_pipeline: HybridPipeline) -> None:
    tiny_pipeline.llm = _StubLLM(category="security_alert", confidence=0.4)
    result = tiny_pipeline.classify("zqx wvu tsr plok mno")
    assert result.stage_used == "abstain"
    assert result.category == UNKNOWN_CATEGORY


def test_explanation_lists_supporting_tokens(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("uafault common service log line gamma", explain=True)
    assert result.explanation is not None
    supporting = [item["token"] for item in result.explanation["supporting"]]
    assert "uafault" in supporting


def test_severity_guard_caps_critical_on_low_confidence() -> None:
    from app.ml.severity import derive_severity

    severity, unconfirmed = derive_severity("CRITICAL", "security_alert", "breach", confidence=40.0)
    assert severity == "High"
    assert unconfirmed is True


def test_batch_dbscan_clusters_only_abstained_lines(tiny_pipeline: HybridPipeline) -> None:
    from app.services.ingest import classify_lines_batch

    unknown = "zqx wvu tsr plok mno"
    lines = (
        ["deadlock detected while updating invoice rows"] * 3
        + ["user session opened for alice"] * 2
        + [unknown] * 6
    )
    results, _templates = classify_lines_batch(
        tiny_pipeline, lines, [None] * len(lines), dbscan_eps=0.25, dbscan_min_samples=5
    )

    rule_rows = [result for result in results if result.rule is not None]
    assert rule_rows and all(result.stage_used == "rule" for result in rule_rows)

    clustered = [result for result in results if result.stage_used == "dbscan"]
    assert clustered, "a repeated unknown line should form a dense cluster"
    for result in clustered:
        assert result.category == UNKNOWN_CATEGORY
        assert result.abstained is True
        assert result.cluster is not None
        assert result.cluster["cluster_id"] != -1
        assert result.cluster["source"] == "batch_dbscan"
        assert any(trace.name == "DBSCAN (batch)" for trace in result.trail)
    # One template, one deterministic label: nothing is assigned at random.
    assert len({result.cluster["cluster_id"] for result in clustered}) == 1

    # A one-off unknown line is noise, so it stays abstained.
    single, _ = classify_lines_batch(tiny_pipeline, [unknown], [None], dbscan_min_samples=5)
    assert single[0].stage_used == "abstain"
    assert single[0].cluster is None


def test_result_is_immutable(tiny_pipeline: HybridPipeline) -> None:
    result = tiny_pipeline.classify("apifault upstream failure", level="ERROR")
    with pytest.raises(Exception):
        result.category = "user_action"  # type: ignore[misc]
