"""Token-level explanations by leave-one-out occlusion.

For each token we remove it, re-embed the sentence and measure how much the
target class probability moves. A positive delta means the token *supported* the
prediction; negative means it argued against it. This is slow by nature, so it
runs only for single interactive predictions (Playground, incident drawer), not
for batch evaluation.
"""

from __future__ import annotations

from typing import Callable, Sequence

import numpy as np

from app.ml.preprocess import preprocess

__all__ = ["explain_tokens"]

#: Tokens shorter than this carry no signal once masked ("the", "id", "__num__").
_MIN_TOKEN_LEN = 3


def _variants(tokens: Sequence[str], limit: int) -> list[tuple[int, str]]:
    """Pick informative tokens and build the text with each one removed."""
    candidates = [i for i, token in enumerate(tokens) if len(token) >= _MIN_TOKEN_LEN]
    if len(candidates) > limit:
        # Longest tokens are the most specific, keep those.
        candidates = sorted(candidates, key=lambda i: len(tokens[i]), reverse=True)[:limit]
        candidates.sort()
    variants: list[tuple[int, str]] = []
    for index in candidates:
        remaining = [t for i, t in enumerate(tokens) if i != index]
        text = " ".join(remaining).strip()
        if text:
            variants.append((index, text))
    return variants


def explain_tokens(
    text: str,
    predict_proba: Callable[[list[str]], np.ndarray],
    target_index: int,
    *,
    max_tokens: int = 12,
    top_k: int = 5,
) -> dict[str, object]:
    """Return the tokens that most raised / lowered ``target_index``."""
    processed = preprocess(text)
    tokens = processed.tokens
    if not tokens:
        return {"baseline_probability": 0.0, "supporting": [], "opposing": [], "scanned": 0}

    variants = _variants(tokens, max_tokens)
    baseline = float(np.asarray(predict_proba([processed.normalized]), dtype=float)[0][target_index])

    if not variants:
        return {
            "baseline_probability": round(baseline, 6),
            "supporting": [],
            "opposing": [],
            "scanned": 0,
        }

    variant_probs = np.asarray(
        predict_proba([text for _, text in variants]), dtype=float
    )[:, target_index]

    deltas = [
        {
            "token": tokens[index],
            "position": index,
            "delta": round(baseline - float(prob), 6),
        }
        for (index, _), prob in zip(variants, variant_probs)
    ]
    deltas.sort(key=lambda d: d["delta"], reverse=True)

    supporting = [d for d in deltas if d["delta"] > 0][:top_k]
    opposing = [d for d in deltas if d["delta"] < 0][-top_k:][::-1]

    return {
        "baseline_probability": round(baseline, 6),
        "supporting": supporting,
        "opposing": opposing,
        "scanned": len(deltas),
    }
