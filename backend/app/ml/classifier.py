"""Stage 2 model: SBERT embeddings -> LogisticRegression -> calibration.

The raw logistic regression is kept separate from the calibrated wrapper so the
UI can show the difference between an uncalibrated and a calibrated probability.
Both are persisted with joblib and loaded by :mod:`app.ml.registry`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from ml import config

__all__ = ["TrainedModel", "fit_base_model", "fit_calibrated", "save_model", "load_model"]


@dataclass
class TrainedModel:
    base: object
    calibrated: object
    classes: tuple[str, ...]
    method: str

    @property
    def n_classes(self) -> int:
        return len(self.classes)

    def predict_proba(self, embeddings: np.ndarray) -> np.ndarray:
        return np.asarray(self.calibrated.predict_proba(embeddings), dtype=float)

    def predict(self, embeddings: np.ndarray) -> np.ndarray:
        return np.asarray(self.classes, dtype=object)[self.predict_proba(embeddings).argmax(axis=1)]

    def top_k(self, probabilities: np.ndarray, k: int = 3) -> list[list[dict[str, object]]]:
        probs = np.atleast_2d(np.asarray(probabilities, dtype=float))
        order = np.argsort(probs, axis=1)[:, ::-1][:, :k]
        return [
            [
                {"category": self.classes[int(idx)], "probability": round(float(row[idx]), 6)}
                for idx in indices
            ]
            for row, indices in zip(probs, order)
        ]


def fit_base_model(
    embeddings: np.ndarray,
    labels: Sequence[str],
    *,
    seed: int = config.SEED,
) -> object:
    from sklearn.linear_model import LogisticRegression

    return LogisticRegression(
        C=config.LOGREG_C,
        max_iter=config.LOGREG_MAX_ITER,
        random_state=seed,
    ).fit(np.asarray(embeddings, dtype=np.float32), np.asarray(labels))


def fit_calibrated(
    base,
    embeddings: np.ndarray,
    labels: Sequence[str],
    *,
    method: str = "sigmoid",
    cv: int = config.CALIBRATION_CV,
    seed: int = config.SEED,
):
    """Fit a cross-validated calibrator around an unfitted clone of ``base``."""
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.base import clone

    calibrator = CalibratedClassifierCV(estimator=clone(base), method=method, cv=cv)
    return calibrator.fit(np.asarray(embeddings, dtype=np.float32), np.asarray(labels))


def save_model(
    model: TrainedModel,
    classifier_path: str | Path,
    calibrator_path: str | Path,
) -> None:
    import joblib

    classifier_path = Path(classifier_path)
    calibrator_path = Path(calibrator_path)
    classifier_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {"base": model.base, "classes": list(model.classes), "method": model.method},
        classifier_path,
    )
    joblib.dump(
        {"calibrated": model.calibrated, "classes": list(model.classes), "method": model.method},
        calibrator_path,
    )


def load_model(classifier_path: str | Path, calibrator_path: str | Path) -> TrainedModel:
    import joblib

    base_payload = joblib.load(classifier_path)
    calibrated_payload = joblib.load(calibrator_path)
    return TrainedModel(
        base=base_payload["base"],
        calibrated=calibrated_payload["calibrated"],
        classes=tuple(calibrated_payload["classes"]),
        method=str(calibrated_payload.get("method", "sigmoid")),
    )
