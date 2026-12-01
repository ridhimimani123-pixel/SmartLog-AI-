"""The one classification implementation used by the API, web import and uploads.

Stage order (cumulative, not vetoes):

0. preprocess (masking, normalization, tokens)
1. regex rules (high-precision pack)
2. SBERT + calibrated logistic regression (top-3, margin, entropy)
3. DBSCAN cluster assignment (context for abstained logs)
4. LLM fallback for Low/abstained logs (disabled until a provider is configured)

The decision table is the one frozen in ``docs/01-ARCHITECTURE.md``. Every stage
records a trace so the Playground can show the real reasoning per log.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

import numpy as np

from app.core.constants import (
    ABSTAIN_PROBABILITY,
    LEVEL_FALLBACK_CATEGORY,
    LLM_MAX_BAND,
    MODEL_DECISION_PROBABILITY,
    SEVERITY_RANK,
    UNKNOWN_CATEGORY,
)
from app.ml.confidence import BAND_ORDER, ConfidenceBreakdown, band_for, blend_confidence
from app.ml.explain import explain_tokens
from app.ml.preprocess import PreprocessedLog, preprocess
from app.ml.rules import RuleMatch, match_rule
from app.ml.severity import LEVEL_SEVERITY_CAP, derive_severity

__all__ = [
    "HybridPipeline",
    "PipelineResult",
    "StageTrace",
    "LLMSuggestion",
    "LLMProvider",
    "NullLLMProvider",
]

#: A rule only settles the answer when the model's probability backs it.
RULE_AGREEMENT_PROBABILITY: float = 0.55
#: A curated high-specificity rule (PAM auth failure, deadlock, Apache error) is
#: strong evidence on its own; confidence never drops below the high band for it.
RULE_CONFIDENCE_FLOOR: float = 85.0


@dataclass(frozen=True)
class StageTrace:
    stage: str
    name: str
    status: str
    detail: str
    latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "latency_ms": round(self.latency_ms, 3),
        }


@dataclass(frozen=True)
class LLMSuggestion:
    category: str
    confidence: float
    rationale: str = ""


class LLMProvider(Protocol):
    name: str

    def suggest(self, text: str, candidates: Sequence[str]) -> LLMSuggestion | None:
        """Return a suggested label, or ``None`` when the provider cannot help."""


class NullLLMProvider:
    """Default provider: never fabricates a label, so the pipeline abstains.

    Phase 7 swaps in a real provider. Until one is configured the honest answer
    for an unfamiliar log is ``unknown_anomaly``, not a guess.
    """

    name = "none"

    def suggest(self, text: str, candidates: Sequence[str]) -> LLMSuggestion | None:
        return None


@dataclass(frozen=True)
class PipelineResult:
    raw_text: str
    normalized: str
    tokens: tuple[str, ...]
    category: str
    confidence: float
    band: str
    severity: str
    severity_unconfirmed: bool
    stage_used: str
    abstained: bool
    needs_review: bool
    llm_suggested: bool
    probability: float
    margin: float
    entropy: float
    ood_distance: float
    ood_risk: float
    top3: tuple[dict[str, Any], ...]
    rule: dict[str, Any] | None
    similar: tuple[dict[str, Any], ...]
    cluster: dict[str, Any] | None
    explanation: dict[str, Any] | None
    trail: tuple[StageTrace, ...]
    latency_ms: float
    model_version: str = ""
    rules_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_text": self.raw_text,
            "normalized": self.normalized,
            "tokens": list(self.tokens),
            "category": self.category,
            "confidence": round(self.confidence, 4),
            "band": self.band,
            "severity": self.severity,
            "severity_unconfirmed": self.severity_unconfirmed,
            "stage_used": self.stage_used,
            "abstained": self.abstained,
            "needs_review": self.needs_review,
            "llm_suggested": self.llm_suggested,
            "probability": round(self.probability, 6),
            "margin": round(self.margin, 6),
            "entropy": round(self.entropy, 6),
            "ood_distance": round(self.ood_distance, 6),
            "ood_risk": round(self.ood_risk, 6),
            "top3": [dict(item) for item in self.top3],
            "rule": self.rule,
            "similar": [dict(item) for item in self.similar],
            "cluster": self.cluster,
            "explanation": self.explanation,
            "trail": [item.to_dict() for item in self.trail],
            "latency_ms": round(self.latency_ms, 3),
            "model_version": self.model_version,
            "rules_version": self.rules_version,
        }


class HybridPipeline:
    """Stateless classifier; safe to call from a threadpool."""

    def __init__(
        self,
        *,
        model,
        ood,
        embedder,
        evidence=None,
        cluster_assigner=None,
        llm: LLMProvider | None = None,
        explain: bool = True,
        knn_k: int | None = None,
    ) -> None:
        self.model = model
        self.ood = ood
        self.embedder = embedder
        self.evidence = evidence
        self.cluster_assigner = cluster_assigner
        self.llm = llm or NullLLMProvider()
        self.explain_enabled = explain
        self.knn_k = int(knn_k or getattr(ood, "k", 5))
        self.classes = tuple(model.classes)
        from app.ml.rules import RULES_VERSION

        self.rules_version = RULES_VERSION

    # --------------------------------------------------------------- utilities
    def _probabilities(self, texts: list[str]) -> np.ndarray:
        vectors = self.embedder.encode(texts)
        return np.asarray(self.model.predict_proba(vectors), dtype=float)

    def _top3(self, probs: np.ndarray) -> tuple[dict[str, Any], ...]:
        order = np.argsort(probs)[::-1][:3]
        return tuple(
            {
                "category": self.classes[int(index)],
                "probability": round(float(probs[index]), 6),
            }
            for index in order
        )

    def _evidence(self, vector: np.ndarray) -> tuple[list[dict[str, Any]], float]:
        if self.evidence is None:
            return [], 0.0
        neighbours = self.evidence.query(vector, k=self.knn_k)
        if not neighbours:
            return [], 0.0
        distance = float(np.mean([n["distance"] for n in neighbours]))
        return neighbours, distance

    # ---------------------------------------------------------------- classify
    def classify(
        self,
        raw_text: str,
        *,
        level: str | None = None,
        system: str | None = None,
        explain: bool | None = None,
        vector: np.ndarray | None = None,
    ) -> PipelineResult:
        started = time.perf_counter()
        trail: list[StageTrace] = []

        # Stage 0 -----------------------------------------------------------
        t0 = time.perf_counter()
        processed: PreprocessedLog = preprocess(raw_text)
        trail.append(
            StageTrace(
                "stage0",
                "Preprocess",
                "ok",
                f"{processed.token_count} tokens, "
                f"{sum(len(v) for v in processed.masked.values())} entities masked",
                (time.perf_counter() - t0) * 1000,
            )
        )

        # Stage 1 -----------------------------------------------------------
        t1 = time.perf_counter()
        rule: RuleMatch | None = match_rule(raw_text)
        trail.append(
            StageTrace(
                "stage1",
                "Regex rules",
                "matched" if rule else "miss",
                (
                    f"{rule.rule_id} -> {rule.category} ({rule.specificity} specificity)"
                    if rule
                    else "no high-precision pattern matched"
                ),
                (time.perf_counter() - t1) * 1000,
            )
        )

        # Stage 2 -----------------------------------------------------------
        t2 = time.perf_counter()
        if vector is None:
            vector = self.embedder.encode([processed.normalized])[0]
        vector = np.asarray(vector, dtype=np.float32).reshape(-1)
        probs = np.asarray(self.model.predict_proba(vector.reshape(1, -1))[0], dtype=float)
        similar, distance = self._evidence(vector)
        breakdown = blend_confidence(probs, distance, self.ood)
        predicted_index = breakdown.predicted_index
        predicted_category = self.classes[predicted_index]
        trail.append(
            StageTrace(
                "stage2",
                "SBERT + calibrated LR",
                "ok",
                f"top1={predicted_category} p={breakdown.probability:.3f} "
                f"margin={breakdown.margin:.3f} entropy={breakdown.entropy:.3f} "
                f"ood={distance:.3f}",
                (time.perf_counter() - t2) * 1000,
            )
        )

        # Stage 3 -----------------------------------------------------------
        cluster_info: dict[str, Any] | None = None
        if self.cluster_assigner is not None and getattr(self.cluster_assigner, "fitted", False):
            t3 = time.perf_counter()
            assignment = self.cluster_assigner.assign(vector.reshape(1, -1))[0]
            cluster_info = dict(assignment)
            trail.append(
                StageTrace(
                    "stage3",
                    "DBSCAN",
                    "noise" if assignment["is_noise"] else "assigned",
                    (
                        "not in any dense cluster"
                        if assignment["is_noise"]
                        else f"cluster {assignment['cluster_id']} "
                        f"(distance {assignment['distance']:.3f})"
                    ),
                    (time.perf_counter() - t3) * 1000,
                )
            )
        else:
            trail.append(StageTrace("stage3", "DBSCAN", "skipped", "no cluster index loaded", 0.0))

        # Decision table -----------------------------------------------------
        stage_used = "model"
        needs_review = False
        llm_suggested = False
        category_index = predicted_index
        category = predicted_category
        rule_payload: dict[str, Any] | None = None
        rule_applied = False

        if rule is not None and rule.category in self.classes:
            rule_index = self.classes.index(rule.category)
            rule_probability = float(probs[rule_index])
            rule_payload = {
                "rule_id": rule.rule_id,
                "category": rule.category,
                "severity": rule.severity,
                "specificity": rule.specificity,
                "description": rule.description,
                "matched_text": rule.matched_text,
                "probability": round(rule_probability, 6),
            }
            agrees = predicted_index == rule_index
            if agrees and rule_probability >= RULE_AGREEMENT_PROBABILITY:
                rule_applied = True
                stage_used = "rule"
                category_index = rule_index
                category = rule.category
                breakdown = blend_confidence(probs, distance, self.ood, index=rule_index)
            elif rule.specificity == "high":
                rule_applied = True
                stage_used = "rule"
                category_index = rule_index
                category = rule.category
                breakdown = blend_confidence(probs, distance, self.ood, index=rule_index)
                needs_review = breakdown.probability < RULE_AGREEMENT_PROBABILITY
                if BAND_ORDER[breakdown.band] > BAND_ORDER[LLM_MAX_BAND]:
                    breakdown = _with_band(breakdown, LLM_MAX_BAND)
            trail.append(
                StageTrace(
                    "stage1",
                    "Rule decision",
                    "used" if rule_applied else "overruled",
                    (
                        f"rule settled {rule.category}"
                        if rule_applied
                        else f"rule ({rule.category}) not used: model disagrees and specificity is "
                        f"{rule.specificity}"
                    ),
                    0.0,
                )
            )

        if rule_applied and rule is not None and rule.specificity == "high":
            breakdown = _with_score(breakdown, max(breakdown.score, RULE_CONFIDENCE_FLOOR))

        if not rule_applied:
            fallback = LEVEL_FALLBACK_CATEGORY.get((level or "").upper())
            if breakdown.probability >= MODEL_DECISION_PROBABILITY:
                # A model that clears the decision probability is a real
                # answer, so it outranks the declared level. The level only
                # decides when the model cannot speak for itself.
                category = predicted_category
                category_index = predicted_index
                stage_used = "model"
                trail.append(
                    StageTrace(
                        "stage2",
                        "Model decision",
                        "used",
                        f"no rule matched; model probability "
                        f"{breakdown.probability:.3f} >= {MODEL_DECISION_PROBABILITY:.2f}",
                        0.0,
                    )
                )
            elif fallback is not None:
                # The line's own level decides the bucket when the model cannot.
                # This is what keeps real syslog/Apache/OpenStack files out of the
                # abstain bucket, and it is deliberately generic: no
                # dataset-specific phrases are involved.
                category = fallback
                category_index = -1
                stage_used = "level"
                breakdown = _with_score(breakdown, _level_only_confidence(breakdown))
                trail.append(
                    StageTrace(
                        "stage1",
                        "Level fallback",
                        "used",
                        f"no rule matched; {level} line -> {fallback}",
                        0.0,
                    )
                )
            else:
                # No rule, no confident model and no declared level: the honest
                # answer is Unknown Anomaly. The model's guess is only a candidate
                # for the LLM stage, never an answer on its own.
                stage_used = "abstain"
                category = UNKNOWN_CATEGORY
                category_index = -1
                needs_review = True
                trail.append(
                    StageTrace(
                        "stage2",
                        "Abstain gate",
                        "abstained",
                        "no rule matched, the model is below the decision "
                        f"probability ({MODEL_DECISION_PROBABILITY:.2f}) and the line "
                        "declares no level",
                        0.0,
                    )
                )

                # Stage 4 ---------------------------------------------------
                t4 = time.perf_counter()
                suggestion = None
                try:
                    suggestion = self.llm.suggest(processed.normalized, self.classes)
                except Exception as exc:  # noqa: BLE001 - a provider must never break ingestion
                    trail.append(
                        StageTrace("stage4", "LLM fallback", "error", f"provider failed: {exc}", 0.0)
                    )
                if (
                    suggestion is not None
                    and suggestion.category in self.classes
                    and suggestion.confidence >= 0.7
                ):
                    llm_index = self.classes.index(suggestion.category)
                    category = suggestion.category
                    category_index = llm_index
                    stage_used = "llm"
                    llm_suggested = True
                    needs_review = True
                    breakdown = blend_confidence(probs, distance, self.ood, index=llm_index)
                    if BAND_ORDER[breakdown.band] > BAND_ORDER[LLM_MAX_BAND]:
                        breakdown = _with_band(breakdown, LLM_MAX_BAND)
                    trail.append(
                        StageTrace(
                            "stage4",
                            "LLM fallback",
                            "used",
                            f"{self.llm.name}: suggested {suggestion.category} "
                            f"(self-confidence {suggestion.confidence:.2f}) - needs review",
                            (time.perf_counter() - t4) * 1000,
                        )
                    )
                else:
                    trail.append(
                        StageTrace(
                            "stage4",
                            "LLM fallback",
                            "unavailable" if suggestion is None else "rejected",
                            (
                                f"{self.llm.name} produced no label; defaulting to {UNKNOWN_CATEGORY}"
                                if suggestion is None
                                else "LLM suggestion was below its own confidence floor"
                            ),
                            (time.perf_counter() - t4) * 1000,
                        )
                    )
                    category = UNKNOWN_CATEGORY
                    category_index = -1

        # A rule is stronger evidence when the line's own level agrees with it.
        if rule_applied and rule is not None and level is not None:
            if _rule_agrees_with_level(rule.severity, level):
                breakdown = _with_score(breakdown, min(99.0, breakdown.score + 4.0))

        # Severity -----------------------------------------------------------
        severity, unconfirmed = derive_severity(
            level, category, processed.normalized, confidence=breakdown.score
        )
        if rule_applied and rule is not None:
            # Failure rules (High/Critical) set a floor: a payment failure logged
            # CRITICAL stays Critical. Routine/maintenance rules (Low/Medium) cap:
            # "ALERT" in a logrotate message must not make a failed rotation
            # Critical, and a routine session line never becomes High.
            if SEVERITY_RANK.get(rule.severity, 0) >= SEVERITY_RANK["High"]:
                if SEVERITY_RANK[rule.severity] > SEVERITY_RANK.get(severity, 0):
                    severity = rule.severity
            elif SEVERITY_RANK.get(severity, 0) > SEVERITY_RANK[rule.severity]:
                severity = rule.severity

        # A rule may raise severity, never past the line's own level: an INFO or
        # DEBUG line must not become Medium/High/Critical because a pattern fired.
        cap = LEVEL_SEVERITY_CAP.get((level or "").upper())
        if cap is not None and SEVERITY_RANK[severity] > SEVERITY_RANK[cap]:
            severity = cap
            unconfirmed = False

        # Explanation --------------------------------------------------------
        explanation = None
        wants_explanation = self.explain_enabled if explain is None else explain
        # A level-only bucket has no model class to explain; an abstained line
        # is explained against the model's best guess so the user can still see
        # why the line looked the way it did. An explanation is never allowed to
        # fail the classification (e.g. a temporarily unavailable embedder).
        explain_target = None
        if wants_explanation:
            if category_index >= 0:
                explain_target = category_index
            elif stage_used == "abstain" and predicted_index >= 0:
                explain_target = predicted_index
        if explain_target is not None:
            try:
                explanation = explain_tokens(
                    processed.normalized,
                    self._probabilities,
                    target_index=explain_target,
                )
            except Exception:  # noqa: BLE001 - explanation is best-effort
                explanation = None

        total_ms = (time.perf_counter() - started) * 1000
        return PipelineResult(
            raw_text=raw_text,
            normalized=processed.normalized,
            tokens=processed.tokens,
            category=category,
            confidence=breakdown.score,
            band=breakdown.band,
            severity=severity,
            severity_unconfirmed=unconfirmed,
            stage_used=stage_used,
            # ``abstained`` describes the pipeline's final decision, not the model
            # blend: a high-specificity rule (or an accepted LLM label) answers
            # the log even when the blend itself was uncertain.
            abstained=category == UNKNOWN_CATEGORY,
            needs_review=needs_review or breakdown.band != "high",
            llm_suggested=llm_suggested,
            probability=breakdown.probability,
            margin=breakdown.margin,
            entropy=breakdown.entropy,
            ood_distance=breakdown.ood_distance,
            ood_risk=breakdown.ood_risk,
            top3=self._top3(probs),
            rule=rule_payload,
            similar=tuple(similar),
            cluster=cluster_info,
            explanation=explanation,
            trail=tuple(trail),
            latency_ms=total_ms,
            model_version=f"sbert-logreg-{getattr(self.model, 'method', 'sigmoid')}",
            rules_version=self.rules_version,
        )


def _level_only_confidence(breakdown: ConfidenceBreakdown) -> float:
    """A level-derived label is a fallback: honest, but never high confidence.

    The model probability still moves the number, so two different lines do not
    receive the same score; the result is capped in the low/medium bands.
    """
    probability = max(0.0, min(1.0, float(breakdown.probability)))
    score = 25.0 + 25.0 * probability
    if breakdown.abstained:
        score -= 5.0
    return max(10.0, min(55.0, score))


def _rule_agrees_with_level(rule_severity: str, level: str) -> bool:
    """True when a failure rule fired on a failure-level line (or a routine one)."""
    rule_failure = SEVERITY_RANK.get(rule_severity, 0) >= SEVERITY_RANK["High"]
    level_failure = (level or "").upper() in {"ERROR", "CRITICAL"}
    return rule_failure == level_failure


def _with_band(breakdown: ConfidenceBreakdown, band: str) -> ConfidenceBreakdown:
    """Copy a breakdown with a capped band (immutability keeps this cheap)."""
    from dataclasses import replace

    return replace(breakdown, band=band)


def _with_score(breakdown: ConfidenceBreakdown, score: float) -> ConfidenceBreakdown:
    """Copy a breakdown with a floored score and the band that score implies."""
    from dataclasses import replace

    return replace(breakdown, score=score, band=band_for(score), abstained=False)
