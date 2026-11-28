from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

DATASET_FILES = (
    "logs_train_pool.jsonl",
    "logs_test.jsonl",
    "logs_unseen.jsonl",
    "logs_all.jsonl",
    "dataset_stats.json",
)


@pytest.fixture(scope="module")
def dataset_dir(project_root: Path) -> Path:
    path = project_root / "data" / "synthetic"
    if not (path / "dataset_stats.json").exists():
        pytest.skip("dataset not generated yet (run backend/ml/generate_dataset.py)")
    return path


def test_dataset_shape(dataset_dir: Path) -> None:
    stats = json.loads((dataset_dir / "dataset_stats.json").read_text(encoding="utf-8"))
    assert stats["total"] >= 8000
    assert stats["counts"]["train_pool"] == 8000
    assert stats["counts"]["test"] == 2000
    assert stats["counts"]["unseen"] == 600
    assert len(stats["category_counts"]["train_pool"]) == 8
    assert "unknown_anomaly" not in stats["category_counts"]["train_pool"]
    assert stats["label_noise"]["target_rate"] == 0.02


def test_records_have_the_shared_schema(dataset_dir: Path) -> None:
    with (dataset_dir / "logs_test.jsonl").open(encoding="utf-8") as handle:
        record = json.loads(handle.readline())
    assert set(record) >= {
        "id",
        "ts",
        "system",
        "service",
        "level",
        "raw_text",
        "category",
        "severity",
        "split",
        "label_source",
    }
    assert record["split"] == "test"
    assert record["phrasing"] == "B"


def test_ids_are_unique_across_all_splits(dataset_dir: Path) -> None:
    ids: set[str] = set()
    for name in ("logs_train_pool.jsonl", "logs_test.jsonl", "logs_unseen.jsonl"):
        with (dataset_dir / name).open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    record_id = json.loads(line)["id"]
                    assert record_id not in ids
                    ids.add(record_id)
    assert len(ids) == 10600


def test_test_labels_are_clean(dataset_dir: Path) -> None:
    with (dataset_dir / "logs_test.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            assert record["noisy_label"] is False
            assert record["category"] == record["true_category"]


def test_unseen_families_are_present(dataset_dir: Path) -> None:
    families: dict[str, int] = {}
    with (dataset_dir / "logs_unseen.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            assert record["category"] == "unknown_anomaly"
            families[record["family"]] = families.get(record["family"], 0) + 1
    assert len(families) == 4
    assert all(count == 150 for count in families.values())


def test_generator_is_byte_identical(tmp_path: Path, project_root: Path) -> None:
    """Run the generator twice into separate DATA_DIRs and compare bytes."""
    script = project_root / "backend" / "ml" / "generate_dataset.py"
    outputs = []
    for run in ("a", "b"):
        target = tmp_path / run
        env = dict(os.environ, SMARTLOG_DATA_DIR=str(target))
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=project_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert result.returncode == 0, result.stderr[-2000:]
        outputs.append(target / "synthetic")

    for name in DATASET_FILES:
        first = (outputs[0] / name).read_bytes()
        second = (outputs[1] / name).read_bytes()
        assert first == second, f"{name} is not reproducible"
