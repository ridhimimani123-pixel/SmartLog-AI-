"""Artifact registry: the only place that knows where the trained model lives.

``backend/ml`` writes these files; ``backend/app`` only reads them. The loader is
cached per process and can be cleared after a retrain hot-swap.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.classifier import TrainedModel, load_model
from app.ml.embedder import Embedder
from app.ml.ood import EvidenceIndex, OODStats

__all__ = [
    "Artifacts",
    "ArtifactPaths",
    "load_artifacts",
    "clear_cache",
    "build_pipeline",
    "paths",
]

PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class ArtifactPaths:
    root: Path

    @property
    def classifier(self) -> Path:
        return self.root / "classifier.joblib"

    @property
    def calibrator(self) -> Path:
        return self.root / "calibrator.joblib"

    @property
    def embeddings(self) -> Path:
        return self.root / "embeddings_train.npy"

    @property
    def train_labels(self) -> Path:
        return self.root / "train_labels.npy"

    @property
    def train_ids(self) -> Path:
        return self.root / "train_ids.npy"

    @property
    def calibration(self) -> Path:
        return self.root / "calibration.json"

    @property
    def metrics(self) -> Path:
        return self.root / "metrics.json"

    @property
    def train_pool(self) -> Path:
        return PROJECT_ROOT / "data" / "synthetic" / "logs_train_pool.jsonl"

    @property
    def embedding_cache(self) -> Path:
        return self.root / "embedding_cache"

    def required(self) -> tuple[Path, ...]:
        return (
            self.classifier,
            self.calibrator,
            self.embeddings,
            self.train_labels,
            self.train_ids,
            self.calibration,
        )

    def missing(self) -> list[Path]:
        return [path for path in self.required() if not path.exists()]


def paths(root: str | Path | None = None) -> ArtifactPaths:
    return ArtifactPaths(Path(root) if root is not None else PROJECT_ROOT / "artifacts")


@dataclass
class Artifacts:
    model: TrainedModel
    ood: OODStats
    evidence: EvidenceIndex
    embedder: Embedder
    calibration: dict[str, Any]
    artifact_paths: ArtifactPaths

    @property
    def ready(self) -> bool:
        return True


_CACHE: dict[str, Artifacts] = {}


def _load_train_texts(paths_: ArtifactPaths, wanted_ids: set[str]) -> dict[str, str]:
    texts: dict[str, str] = {}
    if not paths_.train_pool.exists():
        return texts
    with paths_.train_pool.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            record_id = str(record.get("id", ""))
            if record_id in wanted_ids:
                texts[record_id] = str(record.get("raw_text", ""))
    return texts


def load_artifacts(root: str | Path | None = None, *, force: bool = False) -> Artifacts:
    """Load (and cache) every artifact the serving pipeline needs."""
    artifact_paths = paths(root)
    key = str(artifact_paths.root.resolve())
    if not force and key in _CACHE:
        return _CACHE[key]

    missing = artifact_paths.missing()
    if missing:
        listing = ", ".join(path.name for path in missing)
        raise FileNotFoundError(
            f"missing model artifacts ({listing}); run `python -m backend.ml.train` first"
        )

    calibration = json.loads(artifact_paths.calibration.read_text(encoding="utf-8"))
    model = load_model(artifact_paths.classifier, artifact_paths.calibrator)
    ood = OODStats.from_dict(calibration["ood"])

    embeddings = np.load(artifact_paths.embeddings)
    labels = np.load(artifact_paths.train_labels, allow_pickle=True).astype(str)
    ids = np.load(artifact_paths.train_ids, allow_pickle=True).astype(str)
    texts_by_id = _load_train_texts(artifact_paths, set(ids.tolist()))
    texts = [texts_by_id.get(str(log_id), "") for log_id in ids]
    evidence = EvidenceIndex().fit(embeddings, ids, texts, labels)

    embedder = Embedder(cache_dir=artifact_paths.embedding_cache)
    artifacts = Artifacts(
        model=model,
        ood=ood,
        evidence=evidence,
        embedder=embedder,
        calibration=calibration,
        artifact_paths=artifact_paths,
    )
    _CACHE[key] = artifacts
    return artifacts


def clear_cache() -> None:
    _CACHE.clear()


def build_pipeline(
    artifacts: Artifacts | None = None,
    *,
    llm=None,
    cluster_assigner=None,
    explain: bool = True,
):
    from app.ml.pipeline import HybridPipeline

    loaded = artifacts or load_artifacts()
    return HybridPipeline(
        model=loaded.model,
        ood=loaded.ood,
        embedder=loaded.embedder,
        evidence=loaded.evidence,
        cluster_assigner=cluster_assigner,
        llm=llm,
        explain=explain,
    )
