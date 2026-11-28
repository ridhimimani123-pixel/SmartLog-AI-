"""Paths, seed and model settings for the offline ML scripts."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
BACKEND_DIR: Final[Path] = PROJECT_ROOT / "backend"
DATA_DIR: Final[Path] = Path(os.environ.get("SMARTLOG_DATA_DIR", PROJECT_ROOT / "data"))
SYNTHETIC_DIR: Final[Path] = DATA_DIR / "synthetic"
RAW_DIR: Final[Path] = DATA_DIR / "raw"
ARTIFACTS_DIR: Final[Path] = PROJECT_ROOT / "artifacts"
PLOTS_DIR: Final[Path] = ARTIFACTS_DIR / "plots"

SEED: Final[int] = 42
EMBEDDING_MODEL: Final[str] = "sentence-transformers/all-MiniLM-L6-v2"
TEST_SIZE: Final[float] = 0.20
KNN_K: Final[int] = 5
LABEL_NOISE_RATE: Final[float] = 0.02
AMBIGUITY_RATE: Final[float] = 0.10
TRUNCATION_RATE: Final[float] = 0.04
TYPO_RATE: Final[float] = 0.06

N_TRAIN_POOL: Final[int] = 8_000
N_TEST: Final[int] = 2_000
N_UNSEEN: Final[int] = 600
N_PER_UNSEEN_FAMILY: Final[int] = N_UNSEEN // 4

#: Classifier settings (chosen a priori, not tuned against the test set).
LOGREG_C: Final[float] = 2.0
LOGREG_MAX_ITER: Final[int] = 4_000
CALIBRATION_CV: Final[int] = 3
ECE_BINS: Final[int] = 15

DBSCAN_EPS: Final[float] = 0.35
DBSCAN_MIN_SAMPLES: Final[int] = 5

TRAIN_POOL_FILE: Final[Path] = SYNTHETIC_DIR / "logs_train_pool.jsonl"
TEST_FILE: Final[Path] = SYNTHETIC_DIR / "logs_test.jsonl"
UNSEEN_FILE: Final[Path] = SYNTHETIC_DIR / "logs_unseen.jsonl"
ALL_FILE: Final[Path] = SYNTHETIC_DIR / "logs_all.jsonl"
STATS_FILE: Final[Path] = SYNTHETIC_DIR / "dataset_stats.json"


def ensure_dirs() -> None:
    for path in (SYNTHETIC_DIR, RAW_DIR, ARTIFACTS_DIR, PLOTS_DIR):
        path.mkdir(parents=True, exist_ok=True)
